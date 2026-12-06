"""Durable PostgreSQL authority for published Metis knowledge.

The operations console may keep local work state under ``/home/data``, but a
successful durable publication records the exact object versions, immutable
source binding, release, active publication pointer and audit evidence here.

Production authentication defaults to Microsoft Entra workload identity for
Azure Database for PostgreSQL. An environment-only DSN is supported for
controlled development or migration use; credentials are never stored in Git.
"""
from __future__ import annotations

from src.console_performance_v1 import connect_postgres

import json
import os
from contextlib import ExitStack, contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Mapping

from src.azure_postgres_credential_v1 import (
    azure_postgres_tls_options, postgres_dsn_tls_options, shared_postgres_credential,
)
from src.integrity_kernel import compute_canonical_object_hash, stable_hash

AZURE_POSTGRES_SCOPE = "https://ossrdbms-aad.database.windows.net/.default"
_RELEASE_READER = ContextVar('metis_canonical_release_reader', default=None)
REQUIRED_TABLES = frozenset(
    {
        "canonical_object_versions",
        "publication_releases",
        "publication_release_items",
        "publication_registry",
        "audit_events",
        "source_snapshots",
        "canonical_object_sources",
    }
)


INTERNAL_OBJECT_CHANNEL = "internal_test"
PRODUCTION_OBJECT_CHANNEL = "production"
OBJECT_RELEASE_CHANNELS = frozenset({INTERNAL_OBJECT_CHANNEL, PRODUCTION_OBJECT_CHANNEL})


class CanonicalPublicationStoreError(RuntimeError):
    """Fail-closed durable publication error."""


@dataclass(frozen=True)
class PostgresCanonicalConfig:
    host: str = ""
    database: str = ""
    user: str = ""
    dsn: str = ""

    @classmethod
    def from_environ(cls, environ: Mapping[str, str] | None = None) -> "PostgresCanonicalConfig":
        env = environ if environ is not None else os.environ
        return cls(
            host=str(env.get("METIS_CANONICAL_DB_HOST", "") or "").strip(),
            database=str(env.get("METIS_CANONICAL_DB_NAME", "") or "").strip(),
            user=str(env.get("METIS_CANONICAL_DB_USER", "") or "").strip(),
            dsn=str(env.get("METIS_CANONICAL_DB_DSN", "") or "").strip(),
        )

    def validate(self) -> None:
        if self.dsn:
            return
        if not self.host or not self.database or not self.user:
            raise CanonicalPublicationStoreError("canonical_postgres_configuration_incomplete")


def _timestamp(value: Any) -> datetime:
    raw = str(value or "").strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(raw)
    except ValueError as exc:
        raise CanonicalPublicationStoreError("canonical_publication_timestamp_invalid") from exc


def _timestamp_text(value: Any) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value or "")


def _json_mapping(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError as exc:
            raise CanonicalPublicationStoreError("canonical_postgres_json_invalid") from exc
        if isinstance(parsed, dict):
            return parsed
    raise CanonicalPublicationStoreError("canonical_postgres_json_invalid")


def registry_update_required(current: Mapping[str, Any] | None, *, release_id: str, published_at: str) -> bool:
    """Never move an active publication pointer backwards during replay."""
    if not current:
        return True
    if str(current.get("release_id") or "") == release_id:
        return False
    return _timestamp(current.get("published_at")) < _timestamp(published_at)


def expected_release_item_set(objects: list[dict[str, Any]]) -> set[tuple[str, str, str]]:
    return {
        (
            str(obj["object_id"]),
            str(obj["object_version"]),
            str((obj.get("provenance") or {}).get("content_hash") or ""),
        )
        for obj in objects
    }


class PostgresCanonicalPublicationStore:
    """One transactional authority for canonical versions and published releases."""

    def __init__(
        self,
        config: PostgresCanonicalConfig | None = None,
        *,
        credential: Any | None = None,
    ) -> None:
        self.config = config or PostgresCanonicalConfig.from_environ()
        self.config.validate()
        self._credential = credential

    @contextmanager
    def reuse_release_connection(self):
        """Keep the canonical session for a command. Each release read gets a fresh transaction."""
        with ExitStack() as lifetime:
            connection = None

            @contextmanager
            def read():
                nonlocal connection
                if connection is None:
                    connection = lifetime.enter_context(self._connect())
                with connection.transaction():
                    yield connection

            token = _RELEASE_READER.set((self, read))
            try:
                yield
            finally:
                _RELEASE_READER.reset(token)

    def _connect(self) -> Any:
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as exc:  # pragma: no cover - deployment dependency guard
            raise CanonicalPublicationStoreError("psycopg_unavailable") from exc
        try:
            if self.config.dsn:
                return connect_postgres(psycopg, self.config.dsn, row_factory=dict_row,
                                        connect_timeout=10, **postgres_dsn_tls_options(self.config.dsn))
            credential = self._credential or shared_postgres_credential()
            token = credential.get_token(AZURE_POSTGRES_SCOPE).token
            return connect_postgres(psycopg,
                host=self.config.host,
                dbname=self.config.database,
                user=self.config.user,
                password=token,
                **azure_postgres_tls_options(),
                connect_timeout=10,
                row_factory=dict_row,
            )
        except Exception as exc:
            raise CanonicalPublicationStoreError("canonical_postgres_unavailable") from exc

    def verify_schema(self) -> None:
        """Require provisioned tables; the application runtime never performs DDL."""
        try:
            with self._connect() as con:
                rows = con.execute(
                    "SELECT tablename FROM pg_catalog.pg_tables WHERE schemaname = current_schema()"
                ).fetchall()
        except CanonicalPublicationStoreError:
            raise
        except Exception as exc:
            raise CanonicalPublicationStoreError("canonical_postgres_schema_check_failed") from exc
        present = {str(row["tablename"]) for row in rows}
        missing = sorted(REQUIRED_TABLES - present)
        if missing:
            raise CanonicalPublicationStoreError("canonical_postgres_schema_missing:" + ",".join(missing))

    @staticmethod
    def _canonical_payload(obj: dict[str, Any]) -> tuple[str, str]:
        payload = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        expected = str((obj.get("provenance") or {}).get("content_hash") or "")
        actual = compute_canonical_object_hash(obj)
        if not expected or actual != expected:
            raise CanonicalPublicationStoreError("canonical_object_hash_mismatch")
        return payload, actual

    @staticmethod
    def _audit(
        con: Any,
        *,
        entity_type: str,
        entity_id: str,
        entity_version: str | None,
        event_type: str,
        actor: str,
        event_at: str,
        details: dict[str, Any],
    ) -> None:
        con.execute(
            "INSERT INTO audit_events(entity_type,entity_id,entity_version,event_type,actor,event_at,details) VALUES(%s,%s,%s,%s,%s,%s,%s::jsonb)",
            (
                entity_type,
                entity_id,
                entity_version,
                event_type,
                actor,
                event_at,
                json.dumps(details, sort_keys=True),
            ),
        )

    @staticmethod
    def _object_release_receipt(con: Any, release_id: str, selection: dict[str, Any]) -> str | None:
        row = con.execute(
            """
            SELECT details FROM audit_events
            WHERE entity_type='release' AND entity_id=%s AND event_type='release_published'
            """, (release_id,),
        ).fetchone()
        if row is None:
            return None
        details = _json_mapping(row["details"])
        proof = details.get("object_release") or {}
        if details.get("release_scope") != "knowledge_object" or proof.get("selection") != selection:
            raise CanonicalPublicationStoreError("canonical_confirmation_conflict")
        return release_id

    def object_release_receipt(self, release_id: str, selection: dict[str, Any]) -> str | None:
        try:
            with self._connect() as con:
                return self._object_release_receipt(con, release_id, selection)
        except CanonicalPublicationStoreError:
            raise
        except Exception as exc:
            raise CanonicalPublicationStoreError("canonical_postgres_read_failed") from exc

    def _object_release_cards(self, *, channel: str, where: str, scope: str) -> list[dict[str, Any]]:
        try:
            with self._connect() as con:
                return con.execute(
                    """
                    SELECT r.object_id, r.object_version, r.release_id,
                           e.details->>'snapshot_id' AS snapshot_id,
                           e.details#>>'{object_release,bundle_id}' AS bundle_id,
                           c.canonical_json->'content'->>'clean_text' AS text
                    FROM publication_registry r
                    JOIN canonical_object_versions c USING (object_id,object_version)
                    JOIN audit_events e ON e.entity_type='release' AND e.entity_id=r.release_id
                        AND e.event_type='release_published'
                    WHERE r.state='active' AND """ + where + """
                        AND e.details->>'release_scope'='knowledge_object'
                        AND e.details->'object_release'->'selection'->>'channel'=%s
                    ORDER BY r.object_id
                    """, (scope, channel),
                ).fetchall()
        except Exception as exc:
            raise CanonicalPublicationStoreError("canonical_postgres_read_failed") from exc

    def active_object_release_cards(self, snapshot_id: str, *, channel: str) -> list[dict[str, Any]]:
        return self._object_release_cards(channel=channel, where="e.details->>'snapshot_id'=%s", scope=snapshot_id)

    def active_object_release_line(self, logical_document_id: str, *, channel: str) -> list[dict[str, Any]]:
        return self._object_release_cards(
            channel=channel, where="e.details->>'logical_document_id'=%s", scope=logical_document_id,
        )

    def object_release_cards(self, snapshot_id: str, *, channel: str) -> list[dict[str, Any]]:
        """Read active and historical entries once for the selected document."""
        try:
            with self._connect() as con:
                return con.execute(
                    """
                    SELECT i.release_id, i.object_id, i.object_version,
                           e.details#>>'{object_release,bundle_id}' AS bundle_id,
                           c.canonical_json->'content'->>'clean_text' AS text,
                           CASE WHEN r.release_id IS NOT NULL THEN NULL
                                WHEN rel.status='withdrawn' THEN 'Ingetrokken'
                                WHEN EXISTS (
                                    SELECT 1 FROM audit_events a
                                    WHERE a.entity_type='object' AND a.entity_id=i.object_id
                                        AND a.entity_version=i.object_version AND a.event_type='superseded'
                                        AND a.details->>'previous_release_id'=i.release_id
                                ) THEN 'Vervangen' ELSE 'Historisch' END AS status
                    FROM audit_events e
                    JOIN publication_releases rel ON rel.release_id=e.entity_id
                    JOIN publication_release_items i USING (release_id)
                    JOIN canonical_object_versions c USING (object_id,object_version)
                    LEFT JOIN publication_registry r
                        ON (r.release_id,r.object_id,r.object_version)=(i.release_id,i.object_id,i.object_version)
                        AND r.state='active'
                    WHERE e.entity_type='release' AND e.event_type='release_published'
                        AND e.details->>'snapshot_id'=%s AND e.details->>'release_scope'='knowledge_object'
                        AND e.details#>>'{object_release,selection,channel}'=%s
                    ORDER BY i.object_id, rel.published_at DESC, rel.release_id
                    """, (snapshot_id, channel),
                ).fetchall()
        except Exception as exc:
            raise CanonicalPublicationStoreError("canonical_postgres_read_failed") from exc

    def active_object_releases(self, snapshot_id: str, *, channel: str = INTERNAL_OBJECT_CHANNEL) -> dict[tuple[str, str], str]:
        rows = self.active_object_release_cards(snapshot_id, channel=channel)
        return {(row["object_id"], row["object_version"]): row["release_id"] for row in rows}

    def _active_object_dependencies(self, con: Any, selectors: set[tuple[str, str]], *,
                                    channel: str, lock: bool = False) -> dict[tuple[str, str], dict[str, Any]]:
        if not selectors:
            return {}
        ids, versions = map(list, zip(*sorted(selectors), strict=True))
        query = """
            SELECT c.canonical_json, c.content_hash, r.object_id, r.object_version, r.release_id,
                   r.published_at, rel.release_version, source.source_checksum, source.snapshot_id
            FROM unnest(%s::text[],%s::text[]) AS q(object_id,object_version)
            JOIN publication_registry r USING (object_id,object_version)
            JOIN canonical_object_versions c USING (object_id,object_version)
            JOIN canonical_object_sources s USING (object_id,object_version)
            JOIN source_snapshots source USING (snapshot_id)
            JOIN publication_releases rel USING (release_id)
            JOIN audit_events e ON e.entity_type='release' AND e.entity_id=r.release_id
                AND e.event_type='release_published'
            WHERE r.state='active' AND rel.status='published'
                AND e.details->'object_release'->'selection'->>'channel'=%s
                AND e.details->>'snapshot_id'=source.snapshot_id
                AND e.details->>'source_sha256'=source.source_checksum
                AND e.details->>'source_locator'=source.source_locator
            ORDER BY r.object_id
        """
        if lock:
            query += " FOR SHARE OF r"
        result = {}
        for row in con.execute(query, (ids, versions, channel)).fetchall():
            obj = _json_mapping(row["canonical_json"])
            if compute_canonical_object_hash(obj) != row["content_hash"]:
                raise CanonicalPublicationStoreError("canonical_authority_hash_mismatch")
            identity = (row["object_id"], row["object_version"])
            result[identity] = {
                "binding": {key: row[key] for key in ("object_id", "object_version", "release_id",
                                                     "content_hash", "source_checksum", "snapshot_id")},
                "envelope": {"knowledge_object": obj, "publication": {
                    "release_id": row["release_id"], "release_version": row["release_version"],
                    "published_at": _timestamp_text(row["published_at"]),
                }},
            }
        return result

    def active_object_release_dependencies(self, selectors: set[tuple[str, str]], *,
                                           channel: str = INTERNAL_OBJECT_CHANNEL) -> dict[tuple[str, str], dict]:
        if not selectors:
            return {}
        try:
            with self._connect() as con:
                return self._active_object_dependencies(con, selectors, channel=channel)
        except CanonicalPublicationStoreError:
            raise
        except Exception as exc:
            raise CanonicalPublicationStoreError("canonical_postgres_read_failed") from exc

    @staticmethod
    def _protect_release_scope(con: Any, *, logical_document_id: str, snapshot_id: str,
                               scope: str) -> None:
        if con.execute(
            """
            SELECT 1 FROM publication_registry r
            JOIN audit_events e ON e.entity_type='release' AND e.entity_id=r.release_id
                AND e.event_type='release_published'
            WHERE r.state='active'
                AND (e.details->>'logical_document_id'=NULLIF(%s,'') OR e.details->>'snapshot_id'=%s)
                AND COALESCE(e.details->>'release_scope','document')<>%s
            LIMIT 1
            """, (logical_document_id, snapshot_id, scope),
        ).fetchone():
            raise CanonicalPublicationStoreError("canonical_active_release_scope_conflict")

    @staticmethod
    def _active_object_predecessor(con, *, logical_document_id, release_id, channel, lock=False):
        return con.execute(
            """
            SELECT r.release_id, r.object_id, r.object_version, i.content_hash, r.published_at,
                   c.canonical_json->'content'->>'clean_text' AS text,
                   c.canonical_json->>'confirmed_object_type' AS object_type,
                   e.details->>'snapshot_id' AS snapshot_id,
                   e.details#>>'{object_release,object_lineage_id}' AS object_lineage_id
            FROM publication_registry r
            JOIN publication_release_items i USING (release_id, object_id, object_version)
            JOIN canonical_object_versions c USING (object_id, object_version)
            JOIN audit_events e ON e.entity_type='release' AND e.entity_id=r.release_id
                AND e.event_type='release_published'
            WHERE r.state='active' AND r.release_id=%s
                AND e.details->>'logical_document_id'=%s AND e.details->>'release_scope'='knowledge_object'
                AND e.details->'object_release'->'selection'->>'channel'=%s
                AND c.content_hash=i.content_hash
            """ + (" FOR UPDATE OF r" if lock else ""),
            (release_id, logical_document_id, channel),
        ).fetchone()

    @staticmethod
    def _active_object_dependent(con, *, release_id, object_id, object_version):
        return con.execute(
            """
            SELECT r.release_id FROM publication_registry r
            JOIN audit_events e ON e.entity_type='release' AND e.entity_id=r.release_id
                AND e.event_type='release_published'
            WHERE r.state='active' AND r.release_id<>%s
                AND (e.details->'object_release'->'package'->'dependencies') @> %s::jsonb
            ORDER BY r.release_id LIMIT 1
            """, (release_id, json.dumps([{"release_id": release_id, "object_id": object_id,
                                           "object_version": object_version}])),
        ).fetchone()

    def active_object_dependent_release(self, *, release_id: str, object_id: str, object_version: str) -> str | None:
        """Return the active release that still needs this exact object version, if any."""
        try:
            with self._connect() as con:
                row = self._active_object_dependent(
                    con, release_id=release_id, object_id=object_id, object_version=object_version,
                )
        except Exception as exc:
            raise CanonicalPublicationStoreError("canonical_postgres_read_failed") from exc
        return str(row["release_id"]) if row else None

    def object_replacement_predecessor(self, *, logical_document_id, release_id, channel):
        try:
            with self._connect() as con:
                row = self._active_object_predecessor(
                    con, logical_document_id=logical_document_id, release_id=release_id, channel=channel,
                )
                if row is None:
                    raise CanonicalPublicationStoreError("canonical_expected_release_changed")
                dependent = self._active_object_dependent(con, release_id=release_id, object_id=row["object_id"],
                                                          object_version=row["object_version"])
                if dependent:
                    raise CanonicalPublicationStoreError("canonical_object_replacement_dependency:" + dependent["release_id"])
                return row
        except CanonicalPublicationStoreError:
            raise
        except Exception as exc:
            raise CanonicalPublicationStoreError("canonical_postgres_read_failed") from exc

    def _retire_object_predecessor(self, con, *, selection, predecessor, logical_document_id, published_at):
        row = self._active_object_predecessor(
            con, logical_document_id=logical_document_id,
            release_id=selection["expected_release_id"], channel=selection["channel"], lock=True,
        )
        if (row is None or any(row[key] != value for key, value in predecessor.items())
                or _timestamp(row["published_at"]) >= _timestamp(published_at)):
            raise CanonicalPublicationStoreError("canonical_expected_release_changed")
        dependent = self._active_object_dependent(
            con, release_id=row["release_id"], object_id=row["object_id"], object_version=row["object_version"],
        )
        if dependent:
            raise CanonicalPublicationStoreError("canonical_object_replacement_dependency:" + dependent["release_id"])
        con.execute(
            "DELETE FROM publication_registry WHERE (release_id,object_id,object_version)=(%s,%s,%s)",
            (row["release_id"], row["object_id"], row["object_version"]),
        )

    def object_release_conflicts(self, object_ids: list[str]) -> set[str]:
        try:
            with self._connect() as con:
                return {row["object_id"] for row in con.execute(
                    "SELECT DISTINCT object_id FROM publication_release_items WHERE object_id=ANY(%s)",
                    (object_ids,),
                ).fetchall()}
        except Exception as exc:
            raise CanonicalPublicationStoreError("canonical_postgres_read_failed") from exc

    def object_bundle_receipt(self, bundle_id, *, connection=None):
        with (self._connect() if connection is None else nullcontext(connection)) as con:
            row = con.execute(
                """
                SELECT details, event_at FROM audit_events
                WHERE entity_type='release' AND entity_id=%s AND event_type='object_bundle_published'
                """, (bundle_id,),
            ).fetchone()
            if row:
                return {**_json_mapping(row["details"]), "published_at": _timestamp_text(row["event_at"])}
        return None

    def record_object_bundle(self, con, *, bundle_id, actor, published_at, details):
        self._audit(con, entity_type="release", entity_id=bundle_id, entity_version=None,
                    event_type="object_bundle_published", actor=actor, event_at=published_at, details=details)

    def persist_published_release(
        self,
        *,
        snapshot_id: str,
        source_sha256: str,
        source_locator: str,
        release_id: str,
        release_version: str,
        release_owner: str,
        published_at: str,
        objects: list[dict[str, Any]],
        logical_document_id: str = "",
        working_revision_id: str = "",
        preserve_newer_registry: bool = False,
        decision_graph_release: dict[str, Any] | None = None,
        object_release: dict[str, Any] | None = None,
        connection: Any = None,
    ) -> None:
        """Atomically persist one authorized publication and its Azure lineage."""
        if not objects:
            raise CanonicalPublicationStoreError("canonical_release_empty")
        if len(source_sha256) != 64 or any(ch not in "0123456789abcdefABCDEF" for ch in source_sha256):
            raise CanonicalPublicationStoreError("canonical_source_sha256_invalid")
        if not snapshot_id or not source_locator or not release_id or not release_version or not release_owner:
            raise CanonicalPublicationStoreError("canonical_release_metadata_incomplete")
        if bool(logical_document_id) != bool(working_revision_id):
            raise CanonicalPublicationStoreError("canonical_release_lineage_incomplete")
        _timestamp(published_at)

        prepared = [(obj, *self._canonical_payload(obj)) for obj in objects]
        incoming_items = expected_release_item_set(objects)
        if len(incoming_items) != len(objects):
            raise CanonicalPublicationStoreError("canonical_release_duplicate_object_version")

        predecessor = None
        if object_release is not None:
            selection = object_release["selection"]
            package = object_release["package"]
            predecessor = package.get("predecessor")
            if (bool(predecessor) != bool(selection.get("expected_release_id"))
                    or predecessor and (predecessor["release_id"] != selection["expected_release_id"]
                                        or (predecessor["object_id"], predecessor["object_version"])
                                           == (selection["object_id"], selection["object_version"])
                                        or any(item["release_id"] == predecessor["release_id"]
                                               for item in package["dependencies"]))
                    or not logical_document_id or preserve_newer_registry or decision_graph_release
                    or incoming_items != {(selection["object_id"], selection["object_version"],
                                          selection["content_hash"])}
                    or selection["channel"] not in OBJECT_RELEASE_CHANNELS
                    or selection["package_hash"] != stable_hash(package)
                    or object_release["object_lineage_id"] != (
                        predecessor["object_lineage_id"] if predecessor else selection["object_id"]
                    )
                    or release_id != "release-ko-" + selection["confirmation_id"].replace("-", "")
                    or package["source"].get("source_sha256") != source_sha256
                    or package["source"].get("source_locator") != source_locator
                    or selection["snapshot_id"] != snapshot_id
                    or selection["working_revision_id"] != working_revision_id):
                raise CanonicalPublicationStoreError("canonical_object_release_incomplete")

        try:
            with (self._connect() if connection is None else nullcontext(connection)) as con:
                with con.transaction():
                    if object_release is not None:
                        con.execute("SELECT pg_advisory_xact_lock(2110024, hashtext(%s))", (release_id,))
                        if self._object_release_receipt(con, release_id, selection):
                            return
                    if logical_document_id:
                        # Shared with withdrawal, including when no active row exists.
                        con.execute("SELECT pg_advisory_xact_lock(2110023, hashtext(%s))", (logical_document_id,))
                    self._protect_release_scope(
                        con, logical_document_id=logical_document_id, snapshot_id=snapshot_id,
                        scope="knowledge_object" if object_release is not None else "document",
                    )
                    if predecessor:
                        self._retire_object_predecessor(
                            con, selection=selection, predecessor=predecessor,
                            logical_document_id=logical_document_id, published_at=published_at,
                        )
                    if (object_release is not None and (not predecessor or predecessor["object_id"] != selection["object_id"])
                            and con.execute(
                        "SELECT 1 FROM publication_release_items WHERE object_id=%s LIMIT 1",
                        (selection["object_id"],),
                    ).fetchone()):
                        raise CanonicalPublicationStoreError("canonical_object_release_already_exists")
                    if object_release is not None:
                        dependencies = object_release["package"]["dependencies"]
                        selectors = {(item["object_id"], item["object_version"]) for item in dependencies}
                        active = self._active_object_dependencies(con, selectors, channel=selection["channel"], lock=True)
                        if dependencies != [active[key]["binding"] for key in sorted(active)]:
                            raise CanonicalPublicationStoreError("canonical_object_release_dependencies_changed")
                    existing_source = con.execute(
                        "SELECT source_checksum, source_locator FROM source_snapshots WHERE snapshot_id=%s",
                        (snapshot_id,),
                    ).fetchone()
                    if existing_source:
                        if (
                            str(existing_source["source_checksum"]).lower() != source_sha256.lower()
                            or str(existing_source["source_locator"]) != source_locator
                        ):
                            raise CanonicalPublicationStoreError("canonical_source_snapshot_conflict")
                    else:
                        con.execute(
                            "INSERT INTO source_snapshots(snapshot_id,source_checksum,source_locator,recorded_at) VALUES(%s,%s,%s,%s)",
                            (snapshot_id, source_sha256.lower(), source_locator, published_at),
                        )

                    for obj, payload, content_hash in prepared:
                        object_id = str(obj["object_id"])
                        object_version = str(obj["object_version"])
                        source_checksum = str((obj.get("source") or {}).get("source_checksum") or "")
                        if source_checksum.lower() != source_sha256.lower():
                            raise CanonicalPublicationStoreError("canonical_object_source_mismatch")
                        existing = con.execute(
                            "SELECT content_hash FROM canonical_object_versions WHERE object_id=%s AND object_version=%s",
                            (object_id, object_version),
                        ).fetchone()
                        if existing and str(existing["content_hash"]) != content_hash:
                            raise CanonicalPublicationStoreError("immutable_version_content_conflict")
                        if not existing:
                            con.execute(
                                "INSERT INTO canonical_object_versions(object_id,object_version,document_id,object_type,validation_status,source_checksum,content_hash,canonical_json,imported_at) VALUES(%s,%s,%s,%s,'approved',%s,%s,%s::jsonb,%s)",
                                (
                                    object_id,
                                    object_version,
                                    str(obj["document_id"]),
                                    str(obj.get("confirmed_object_type") or obj["object_type"]),
                                    source_sha256.lower(),
                                    content_hash,
                                    payload,
                                    published_at,
                                ),
                            )
                            self._audit(
                                con,
                                entity_type="object",
                                entity_id=object_id,
                                entity_version=object_version,
                                event_type="canonical_imported",
                                actor=release_owner,
                                event_at=published_at,
                                details={"content_hash": content_hash, "snapshot_id": snapshot_id},
                            )
                        con.execute(
                            "INSERT INTO canonical_object_sources(object_id,object_version,snapshot_id) VALUES(%s,%s,%s) ON CONFLICT(object_id,object_version) DO NOTHING",
                            (object_id, object_version, snapshot_id),
                        )
                        link = con.execute(
                            "SELECT snapshot_id FROM canonical_object_sources WHERE object_id=%s AND object_version=%s",
                            (object_id, object_version),
                        ).fetchone()
                        if not link or str(link["snapshot_id"]) != snapshot_id:
                            raise CanonicalPublicationStoreError("canonical_object_source_link_conflict")

                    existing_release = con.execute(
                        "SELECT release_version,release_owner,status,published_at FROM publication_releases WHERE release_id=%s",
                        (release_id,),
                    ).fetchone()
                    if existing_release:
                        metadata_matches = (
                            str(existing_release["release_version"]) == release_version
                            and str(existing_release["release_owner"]) == release_owner
                            and _timestamp(existing_release["published_at"]) == _timestamp(published_at)
                        )
                        if str(existing_release["status"]) == "withdrawn" and metadata_matches:
                            raise CanonicalPublicationStoreError("stale_release_replay")
                        if not metadata_matches or str(existing_release["status"]) != "published":
                            raise CanonicalPublicationStoreError("canonical_release_conflict")
                        rows = con.execute(
                            "SELECT object_id,object_version,content_hash FROM publication_release_items WHERE release_id=%s",
                            (release_id,),
                        ).fetchall()
                        stored_items = {
                            (str(row["object_id"]), str(row["object_version"]), str(row["content_hash"]))
                            for row in rows
                        }
                        if stored_items != incoming_items:
                            raise CanonicalPublicationStoreError("canonical_release_item_set_conflict")
                    else:
                        con.execute(
                            "INSERT INTO publication_releases(release_id,release_version,release_owner,status,created_at,published_at) VALUES(%s,%s,%s,'published',%s,%s)",
                            (release_id, release_version, release_owner, published_at, published_at),
                        )

                    predecessor_rows: list[dict[str, Any]] = []
                    predecessor_release_ids: set[str] = set()
                    preserve_document_registry = False
                    if logical_document_id and object_release is None:
                        withdrawn_barrier = con.execute(
                            """
                            SELECT rel.withdrawn_at
                            FROM audit_events ev
                            JOIN publication_releases rel ON rel.release_id=ev.entity_id
                            WHERE ev.entity_type='release'
                              AND ev.event_type='release_published'
                              AND ev.details->>'logical_document_id'=%s
                              AND COALESCE(ev.details->>'release_scope','document')='document'
                              AND rel.status='withdrawn'
                              AND rel.withdrawn_at IS NOT NULL
                            ORDER BY rel.withdrawn_at DESC
                            LIMIT 1
                            """,
                            (logical_document_id,),
                        ).fetchone()
                        if withdrawn_barrier and _timestamp(published_at) <= _timestamp(withdrawn_barrier["withdrawn_at"]):
                            if not preserve_newer_registry:
                                raise CanonicalPublicationStoreError("stale_release_replay")
                            preserve_document_registry = True

                        predecessor_rows = con.execute(
                            """
                            SELECT r.object_id, r.object_version, r.release_id, r.published_at
                            FROM publication_registry r
                            JOIN audit_events ev
                              ON ev.entity_type='release'
                             AND ev.entity_id=r.release_id
                             AND ev.event_type='release_published'
                            WHERE r.state='active'
                              AND ev.details->>'logical_document_id'=%s
                              AND r.release_id<>%s
                            FOR UPDATE OF r
                            """,
                            (logical_document_id, release_id),
                        ).fetchall()
                        predecessor_release_ids = {str(row["release_id"]) for row in predecessor_rows}
                        if len(predecessor_release_ids) > 1:
                            raise CanonicalPublicationStoreError("canonical_active_predecessor_ambiguous")
                        if predecessor_rows and any(
                            _timestamp(row["published_at"]) >= _timestamp(published_at)
                            for row in predecessor_rows
                        ):
                            if not preserve_newer_registry:
                                raise CanonicalPublicationStoreError("stale_release_replay")
                            preserve_document_registry = True
                            predecessor_rows = []
                            predecessor_release_ids = set()

                    for obj, _payload, content_hash in prepared:
                        object_id = str(obj["object_id"])
                        object_version = str(obj["object_version"])
                        current = con.execute(
                            """
                            SELECT object_version,release_id,state,published_at,
                                   EXISTS (SELECT 1 FROM audit_events e WHERE e.entity_type='release'
                                       AND e.entity_id=r.release_id AND e.event_type='release_published'
                                       AND e.details->>'release_scope'='knowledge_object') AS object_release
                            FROM publication_registry r WHERE r.object_id=%s FOR UPDATE OF r
                            """,
                            (object_id,),
                        ).fetchone()
                        if object_release is not None and current is not None:
                            raise CanonicalPublicationStoreError("canonical_object_release_already_exists")
                        if object_release is None and current and current.get("object_release"):
                            raise CanonicalPublicationStoreError("canonical_active_release_scope_conflict")
                        advance = (
                            False
                            if preserve_document_registry
                            else registry_update_required(current, release_id=release_id, published_at=published_at)
                        )
                        if current and str(current["release_id"]) != release_id and not advance:
                            if not existing_release and not preserve_newer_registry:
                                raise CanonicalPublicationStoreError("stale_release_replay")

                        if not existing_release:
                            action = (
                                "supersede"
                                if predecessor or current and str(current["release_id"]) != release_id and advance
                                else "publish"
                            )
                            prior = predecessor or current
                            replaces = str(prior["object_version"]) if action == "supersede" else None
                            con.execute(
                                "INSERT INTO publication_release_items(release_id,object_id,object_version,action,replaces_object_version,content_hash) VALUES(%s,%s,%s,%s,%s,%s)",
                                (release_id, object_id, object_version, action, replaces, content_hash),
                            )
                            if action == "supersede":
                                self._audit(
                                    con,
                                    entity_type="object",
                                    entity_id=prior.get("object_id", object_id),
                                    entity_version=replaces,
                                    event_type="superseded",
                                    actor=release_owner,
                                    event_at=published_at,
                                    details={
                                        "superseded_by_version": object_version, "release_id": release_id,
                                        **({"previous_release_id": predecessor["release_id"],
                                            "logical_document_id": logical_document_id} if predecessor else {}),
                                    },
                                )

                        if advance:
                            registry_insert = (
                                "INSERT INTO publication_registry(object_id,object_version,release_id,state,"
                                "published_at,unpublished_at,unpublish_reason) VALUES(%s,%s,%s,'active',%s,NULL,NULL)"
                            )
                            if object_release is None:
                                registry_insert += (
                                    " ON CONFLICT(object_id) DO UPDATE SET object_version=EXCLUDED.object_version,"
                                    "release_id=EXCLUDED.release_id,state='active',published_at=EXCLUDED.published_at,"
                                    "unpublished_at=NULL,unpublish_reason=NULL"
                                )
                            con.execute(registry_insert, (object_id, object_version, release_id, published_at))
                            self._audit(
                                con,
                                entity_type="object",
                                entity_id=object_id,
                                entity_version=object_version,
                                event_type="published",
                                actor=release_owner,
                                event_at=published_at,
                                details={"release_id": release_id, "snapshot_id": snapshot_id},
                            )
                        elif not existing_release and preserve_newer_registry:
                            self._audit(
                                con,
                                entity_type="object",
                                entity_id=object_id,
                                entity_version=object_version,
                                event_type="published",
                                actor=release_owner,
                                event_at=published_at,
                                details={
                                    "release_id": release_id,
                                    "snapshot_id": snapshot_id,
                                    "historical_recovery": True,
                                    "registry_preserved": True,
                                },
                            )

                    if predecessor_release_ids:
                        con.execute(
                            "DELETE FROM publication_registry WHERE release_id = ANY(%s)",
                            (list(predecessor_release_ids),),
                        )
                        for row in predecessor_rows:
                            self._audit(
                                con,
                                entity_type="object",
                                entity_id=str(row["object_id"]),
                                entity_version=str(row["object_version"]),
                                event_type="superseded",
                                actor=release_owner,
                                event_at=published_at,
                                details={
                                    "superseded_by_release_id": release_id,
                                    "logical_document_id": logical_document_id,
                                },
                            )

                    release_event = con.execute(
                        "SELECT 1 FROM audit_events WHERE entity_type='release' AND entity_id=%s AND event_type='release_published' LIMIT 1",
                        (release_id,),
                    ).fetchone()
                    if not release_event:
                        self._audit(
                            con,
                            entity_type="release",
                            entity_id=release_id,
                            entity_version=release_version,
                            event_type="release_published",
                            actor=release_owner,
                            event_at=published_at,
                            details={
                                "item_count": len(prepared),
                                "snapshot_id": snapshot_id,
                                "source_sha256": source_sha256.lower(),
                                "source_locator": source_locator,
                                "logical_document_id": logical_document_id,
                                "working_revision_id": working_revision_id,
                                **({"decision_graph_release": decision_graph_release} if decision_graph_release else {}),
                                **({"release_scope": "knowledge_object", "object_release": object_release}
                                   if object_release is not None else {}),
                            },
                        )
        except CanonicalPublicationStoreError:
            raise
        except Exception as exc:
            raise CanonicalPublicationStoreError("canonical_postgres_write_failed") from exc

    def withdraw_object_release(
        self, *, snapshot_id: str, logical_document_id: str, object_id: str, object_version: str,
        release_id: str, channel: str, actor: str, actor_id: str, reason: str, withdrawn_at: str,
    ) -> str:
        """End precisely one existing serving pointer and retain its exact evidence."""
        if channel not in OBJECT_RELEASE_CHANNELS or not all(
            (snapshot_id, logical_document_id, object_id, object_version, release_id, actor, actor_id, reason.strip())
        ):
            raise CanonicalPublicationStoreError("canonical_object_withdrawal_incomplete")
        reason = reason.strip()
        _timestamp(withdrawn_at)
        try:
            with self._connect() as con, con.transaction():
                con.execute("SELECT pg_advisory_xact_lock(2110023, hashtext(%s))", (logical_document_id,))
                release = con.execute(
                    """
                    SELECT rel.status, rel.published_at, rel.release_version
                    FROM publication_releases rel
                    JOIN publication_release_items i USING (release_id)
                    JOIN audit_events e ON e.entity_type='release' AND e.entity_id=rel.release_id
                        AND e.event_type='release_published'
                    WHERE rel.release_id=%s AND i.object_id=%s AND i.object_version=%s
                        AND e.details->>'logical_document_id'=%s AND e.details->>'snapshot_id'=%s
                        AND e.details->>'item_count'='1'
                        AND e.details->>'release_scope'='knowledge_object'
                        AND e.details->'object_release'->'selection'->>'channel'=%s
                    """, (release_id, object_id, object_version, logical_document_id, snapshot_id, channel),
                ).fetchone()
                if release is None:
                    raise CanonicalPublicationStoreError("canonical_expected_release_changed")
                receipt = {"snapshot_id": snapshot_id, "logical_document_id": logical_document_id,
                           "channel": channel, "actor_id": actor_id, "reason": reason,
                           "object_id": object_id, "object_version": object_version}
                if release["status"] == "withdrawn":
                    previous = con.execute(
                        """
                        SELECT details FROM audit_events WHERE entity_type='release' AND entity_id=%s
                            AND event_type='release_withdrawn'
                        """, (release_id,),
                    ).fetchone()
                    if previous is None or _json_mapping(previous["details"]) != receipt:
                        raise CanonicalPublicationStoreError("canonical_confirmation_conflict")
                    return release_id

                if release["status"] != "published" or not con.execute(
                    """
                    SELECT 1 FROM publication_registry WHERE object_id=%s AND object_version=%s
                        AND release_id=%s AND state='active' FOR UPDATE
                    """, (object_id, object_version, release_id),
                ).fetchone():
                    raise CanonicalPublicationStoreError("canonical_expected_release_changed")
                dependent = self._active_object_dependent(
                    con, release_id=release_id, object_id=object_id, object_version=object_version,
                )
                if dependent:
                    raise CanonicalPublicationStoreError("canonical_object_withdrawal_dependency:" + dependent["release_id"])
                if _timestamp(withdrawn_at) < _timestamp(release["published_at"]):
                    raise CanonicalPublicationStoreError("canonical_withdrawal_timestamp_invalid")

                con.execute(
                    """
                    UPDATE publication_registry SET state='emergency_unpublished', unpublished_at=%s,
                        unpublish_reason=%s WHERE object_id=%s AND object_version=%s AND release_id=%s
                    """, (withdrawn_at, reason, object_id, object_version, release_id),
                )
                con.execute(
                    "UPDATE publication_releases SET status='withdrawn', withdrawn_at=%s WHERE release_id=%s",
                    (withdrawn_at, release_id),
                )
                self._audit(con, entity_type="object", entity_id=object_id, entity_version=object_version,
                            event_type="release_withdrawal_unpublished", actor=actor, event_at=withdrawn_at,
                            details={**receipt, "release_id": release_id})
                self._audit(con, entity_type="release", entity_id=release_id,
                            entity_version=release["release_version"], event_type="release_withdrawn",
                            actor=actor, event_at=withdrawn_at, details=receipt)
                return release_id
        except CanonicalPublicationStoreError:
            raise
        except Exception as exc:
            raise CanonicalPublicationStoreError("canonical_postgres_write_failed") from exc

    def withdraw_logical_document(
        self,
        *,
        logical_document_id: str,
        expected_release_id: str,
        actor: str,
        reason: str,
        withdrawn_at: str,
    ) -> dict[str, Any]:
        """Withdraw exactly the confirmed release, never a newer serving release."""
        logical_document_id = str(logical_document_id or "").strip()
        expected_release_id = str(expected_release_id or "").strip()
        actor = str(actor or "").strip()
        reason = str(reason or "").strip()
        if not logical_document_id:
            raise CanonicalPublicationStoreError("canonical_logical_document_id_required")
        if not expected_release_id:
            raise CanonicalPublicationStoreError("canonical_expected_release_required")
        if not actor:
            raise CanonicalPublicationStoreError("canonical_withdrawal_actor_required")
        if not reason:
            raise CanonicalPublicationStoreError("canonical_withdrawal_reason_required")
        _timestamp(withdrawn_at)

        try:
            with self._connect() as con:
                with con.transaction():
                    con.execute("SELECT pg_advisory_xact_lock(2110023, hashtext(%s))", (logical_document_id,))
                    self._protect_release_scope(
                        con, logical_document_id=logical_document_id, snapshot_id="", scope="document",
                    )
                    active_rows = con.execute(
                        """
                        SELECT r.object_id,
                               r.object_version,
                               r.release_id,
                               rel.release_version,
                               rel.status,
                               rel.published_at
                        FROM publication_registry r
                        JOIN audit_events ev
                          ON ev.entity_type='release'
                         AND ev.entity_id=r.release_id
                         AND ev.event_type='release_published'
                        JOIN publication_releases rel ON rel.release_id=r.release_id
                        WHERE r.state='active'
                          AND ev.details->>'logical_document_id'=%s
                        FOR UPDATE OF r
                        """,
                        (logical_document_id,),
                    ).fetchall()
                    active_release_ids = {str(row["release_id"]) for row in active_rows}
                    if len(active_release_ids) > 1:
                        raise CanonicalPublicationStoreError("canonical_active_predecessor_ambiguous")
                    if not active_rows:
                        withdrawn = con.execute(
                            """
                            SELECT rel.release_id, rel.release_version
                            FROM audit_events ev
                            JOIN publication_releases rel ON rel.release_id=ev.entity_id
                            WHERE ev.entity_type='release'
                              AND ev.event_type='release_published'
                              AND ev.details->>'logical_document_id'=%s
                              AND COALESCE(ev.details->>'release_scope','document')='document'
                              AND rel.status='withdrawn'
                            ORDER BY rel.withdrawn_at DESC NULLS LAST
                            LIMIT 1
                            """,
                            (logical_document_id,),
                        ).fetchone()
                        if withdrawn:
                            if str(withdrawn["release_id"]) != expected_release_id:
                                raise CanonicalPublicationStoreError("canonical_expected_release_changed")
                            return {
                                "status": "PASS",
                                "logical_document_id": logical_document_id,
                                "release_id": str(withdrawn["release_id"]),
                                "withdrawn_active_objects": 0,
                                "idempotent": True,
                            }
                        raise CanonicalPublicationStoreError("canonical_active_release_missing")

                    release_id = next(iter(active_release_ids))
                    if release_id != expected_release_id:
                        raise CanonicalPublicationStoreError("canonical_expected_release_changed")
                    release = active_rows[0]
                    if str(release["status"]) != "published":
                        raise CanonicalPublicationStoreError("canonical_release_status_invalid")
                    if _timestamp(withdrawn_at) < _timestamp(release["published_at"]):
                        raise CanonicalPublicationStoreError("canonical_withdrawal_timestamp_invalid")

                    con.execute(
                        """
                        UPDATE publication_registry
                        SET state='emergency_unpublished',
                            unpublished_at=%s,
                            unpublish_reason=%s
                        WHERE release_id=%s AND state='active'
                        """,
                        (withdrawn_at, reason, release_id),
                    )
                    con.execute(
                        "UPDATE publication_releases SET status='withdrawn', withdrawn_at=%s WHERE release_id=%s",
                        (withdrawn_at, release_id),
                    )
                    for row in active_rows:
                        self._audit(
                            con,
                            entity_type="object",
                            entity_id=str(row["object_id"]),
                            entity_version=str(row["object_version"]),
                            event_type="release_withdrawal_unpublished",
                            actor=actor,
                            event_at=withdrawn_at,
                            details={
                                "reason": reason,
                                "release_id": release_id,
                                "logical_document_id": logical_document_id,
                            },
                        )
                    self._audit(
                        con,
                        entity_type="release",
                        entity_id=release_id,
                        entity_version=str(release["release_version"]),
                        event_type="release_withdrawn",
                        actor=actor,
                        event_at=withdrawn_at,
                        details={
                            "reason": reason,
                            "logical_document_id": logical_document_id,
                            "affected_active_objects": len(active_rows),
                        },
                    )
                    return {
                        "status": "PASS",
                        "logical_document_id": logical_document_id,
                        "release_id": release_id,
                        "withdrawn_active_objects": len(active_rows),
                        "idempotent": False,
                    }
        except CanonicalPublicationStoreError:
            raise
        except Exception as exc:
            raise CanonicalPublicationStoreError("canonical_postgres_write_failed") from exc

    def object_publication_membership(
        self, snapshot_id: str, object_tuples: list[tuple[str, str, str]], *, connection: Any = None,
    ) -> dict[tuple[str, str, str], dict[str, Any]]:
        """Read exact selected-tuple history and registry facts in one SQL snapshot.

        No content validation or lifecycle policy is performed here. In
        particular, a missing registry row can be a legitimate successor cutover.
        Later logical-release evidence requires recorded activation; a recovery
        event that preserved the registry does not establish that fact.
        """
        if not snapshot_id:
            raise CanonicalPublicationStoreError("canonical_snapshot_id_required")
        selected = list(dict.fromkeys(object_tuples))
        if not selected:
            return {}
        if any(len(row) != 3 or not row[0] or not row[1]
               or len(row[2]) != 64 or any(c not in "0123456789abcdef" for c in row[2])
               for row in selected):
            raise CanonicalPublicationStoreError("canonical_object_selector_invalid")
        ids, versions, hashes = map(list, zip(*selected))
        try:
            with (nullcontext(connection) if connection is not None else self._connect()) as con:
                rows = con.execute(
                    """
                    WITH selected AS (
                        SELECT * FROM unnest(%s::text[],%s::text[],%s::text[])
                            AS chosen(object_id,object_version,content_hash)
                    )
                    SELECT chosen.*, %s::text AS snapshot_id,
                           history.release_id,history.release_status,
                           history.published_at,history.logical_document_id,
                           r.object_version AS registry_object_version,
                           current.content_hash AS registry_content_hash,
                           r.release_id AS registry_release_id,r.state AS registry_state,
                           r.unpublished_at AS registry_unpublished_at,
                           r.unpublish_reason AS registry_unpublish_reason,
                           current_source.snapshot_id AS registry_snapshot_id,
                           EXISTS (
                               SELECT 1 FROM publication_release_items active_item
                               WHERE active_item.release_id=r.release_id
                                 AND active_item.object_id=r.object_id
                                 AND active_item.object_version=r.object_version
                                 AND active_item.content_hash=current.content_hash
                           ) AS registry_has_release_item,
                           recovery.details->'historical_recovery' AS historical_recovery,
                           recovery.details->'registry_preserved' AS registry_preserved,
                           superseded.successor_release_id,superseded.event_at AS superseded_at,
                           withdrawn.event_at AS withdrawn_at,
                           later.release_id AS later_logical_release_id,
                           later.published_at AS later_logical_release_at
                    FROM selected chosen
                    LEFT JOIN LATERAL (
                        SELECT i.release_id,rel.status AS release_status,rel.published_at,
                               ev.details->>'logical_document_id' AS logical_document_id,
                               COALESCE(ev.details->>'release_scope','document') AS release_scope
                        FROM canonical_object_sources source
                        JOIN canonical_object_versions canonical
                          ON canonical.object_id=source.object_id
                         AND canonical.object_version=source.object_version
                        JOIN publication_release_items i
                          ON i.object_id=canonical.object_id
                         AND i.object_version=canonical.object_version
                         AND i.content_hash=canonical.content_hash
                        JOIN publication_releases rel ON rel.release_id=i.release_id
                        JOIN audit_events ev ON ev.entity_type='release'
                         AND ev.entity_id=rel.release_id AND ev.event_type='release_published'
                        WHERE source.snapshot_id=%s
                          AND ev.details->>'snapshot_id'=source.snapshot_id
                          AND source.object_id=chosen.object_id
                          AND source.object_version=chosen.object_version
                          AND canonical.content_hash=chosen.content_hash
                        ORDER BY rel.published_at DESC,rel.release_id DESC
                        LIMIT 1
                    ) history ON TRUE
                    LEFT JOIN publication_registry r ON r.object_id=chosen.object_id
                    LEFT JOIN canonical_object_versions current
                      ON current.object_id=r.object_id AND current.object_version=r.object_version
                    LEFT JOIN canonical_object_sources current_source
                      ON current_source.object_id=r.object_id
                     AND current_source.object_version=r.object_version
                    LEFT JOIN LATERAL (
                        SELECT ev.details FROM audit_events ev
                        WHERE ev.entity_type='object' AND ev.entity_id=chosen.object_id
                          AND ev.entity_version=chosen.object_version AND ev.event_type='published'
                          AND ev.details->>'release_id'=history.release_id
                        ORDER BY ev.event_at DESC,ev.event_id DESC LIMIT 1
                    ) recovery ON TRUE
                    LEFT JOIN LATERAL (
                        SELECT target.release_id AS successor_release_id,ev.event_at
                        FROM audit_events ev
                        JOIN publication_releases target ON target.release_id=COALESCE(
                            ev.details->>'superseded_by_release_id',ev.details->>'release_id')
                        JOIN audit_events target_event ON target_event.entity_type='release'
                         AND target_event.entity_id=target.release_id
                         AND target_event.event_type='release_published'
                        WHERE ev.entity_type='object' AND ev.entity_id=chosen.object_id
                          AND ev.entity_version=chosen.object_version AND ev.event_type='superseded'
                          AND target.published_at>history.published_at
                          AND (history.release_scope='document'
                               OR ev.details->>'previous_release_id'=history.release_id)
                          AND (COALESCE(ev.details->>'logical_document_id','')=''
                               OR ev.details->>'logical_document_id'=history.logical_document_id)
                        ORDER BY ev.event_at DESC,ev.event_id DESC LIMIT 1
                    ) superseded ON TRUE
                    LEFT JOIN LATERAL (
                        SELECT ev.event_at FROM audit_events ev
                        WHERE ev.entity_type='object' AND ev.entity_id=chosen.object_id
                          AND ev.entity_version=chosen.object_version
                          AND ev.event_type='release_withdrawal_unpublished'
                          AND ev.details->>'release_id'=history.release_id
                        ORDER BY ev.event_at DESC,ev.event_id DESC LIMIT 1
                    ) withdrawn ON TRUE
                    LEFT JOIN LATERAL (
                        SELECT rel.release_id,rel.published_at
                        FROM audit_events ev
                        JOIN publication_releases rel ON rel.release_id=ev.entity_id
                        WHERE ev.entity_type='release' AND ev.event_type='release_published'
                          AND history.release_scope='document'
                          AND COALESCE(ev.details->>'release_scope','document')='document'
                          AND COALESCE(history.logical_document_id,'')<>''
                          AND ev.details->>'logical_document_id'=history.logical_document_id
                          AND rel.published_at>history.published_at
                          AND (
                              EXISTS (
                                  SELECT 1 FROM publication_registry activated
                                  WHERE activated.release_id=rel.release_id AND activated.state='active'
                              ) OR EXISTS (
                                  SELECT 1 FROM audit_events activation
                                  WHERE activation.entity_type='object' AND activation.event_type='published'
                                    AND activation.details->>'release_id'=rel.release_id
                                    AND COALESCE(activation.details->>'historical_recovery','false')<>'true'
                                    AND COALESCE(activation.details->>'registry_preserved','false')<>'true'
                              )
                          )
                        ORDER BY rel.published_at DESC,rel.release_id DESC LIMIT 1
                    ) later ON TRUE
                    """, (ids, versions, hashes, snapshot_id, snapshot_id),
                ).fetchall()
        except CanonicalPublicationStoreError:
            raise
        except Exception as exc:
            raise CanonicalPublicationStoreError("canonical_object_membership_read_failed") from exc
        return {
            (str(row["object_id"]), str(row["object_version"]), str(row["content_hash"])):
                {key: _timestamp_text(value) if isinstance(value, datetime) else value
                 for key, value in row.items()}
            for row in rows
        }

    def publication_reference_observation(self, selectors: list[tuple[str, str, str, str]]):
        from src.publication.publication_reference_read_v1 import observe

        try:
            return observe(self, selectors)
        except CanonicalPublicationStoreError:
            raise
        except Exception as exc:
            raise CanonicalPublicationStoreError("publication_reference_read_failed") from exc

    def active_registry_summary(self, snapshot_id: str) -> list[dict[str, Any]]:
        """Stored registry metadata only; no canonical-content/integrity preflight."""
        try:
            with self._connect() as con:
                rows = con.execute("""
                    SELECT r.object_id,r.release_id,rel.release_version,r.published_at
                    FROM publication_registry r
                    JOIN publication_releases rel ON rel.release_id=r.release_id
                    JOIN canonical_object_versions c
                      ON c.object_id=r.object_id AND c.object_version=r.object_version
                    JOIN canonical_object_sources s
                      ON s.object_id=c.object_id AND s.object_version=c.object_version
                    WHERE r.state='active' AND s.snapshot_id=%s
                    ORDER BY r.object_id
                """, (snapshot_id,)).fetchall()
            return [{"object_id": str(row["object_id"]), "release_id": str(row["release_id"]),
                     "release_version": str(row["release_version"]),
                     "published_at": _timestamp_text(row["published_at"])} for row in rows]
        except CanonicalPublicationStoreError:
            raise
        except Exception as exc:
            raise CanonicalPublicationStoreError("canonical_postgres_read_failed") from exc

    def active_publication_rows(self, *, connection: Any = None) -> list[dict[str, Any]]:
        """Read the complete active publication set used to derive API projection."""
        try:
            with (nullcontext(connection) if connection is not None else self._connect()) as con:
                rows = con.execute(
                    """
                    SELECT c.canonical_json,
                           c.content_hash,
                           r.release_id,
                           rel.release_version,
                           rel.release_owner,
                           r.published_at,
                           s.snapshot_id
                    FROM publication_registry r
                    JOIN canonical_object_versions c
                      ON c.object_id=r.object_id AND c.object_version=r.object_version
                    JOIN publication_releases rel
                      ON rel.release_id=r.release_id
                    JOIN canonical_object_sources s
                      ON s.object_id=c.object_id AND s.object_version=c.object_version
                    WHERE r.state='active'
                    ORDER BY c.object_id
                    """
                ).fetchall()
        except CanonicalPublicationStoreError:
            raise
        except Exception as exc:
            raise CanonicalPublicationStoreError("canonical_postgres_read_failed") from exc

        out: list[dict[str, Any]] = []
        for row in rows:
            obj = _json_mapping(row["canonical_json"])
            actual = compute_canonical_object_hash(obj)
            if actual != str(row["content_hash"]):
                raise CanonicalPublicationStoreError("canonical_authority_hash_mismatch")
            out.append(
                {
                    "knowledge_object": obj,
                    "publication": {
                        "release_id": str(row["release_id"]),
                        "release_version": str(row["release_version"]),
                        "published_at": _timestamp_text(row["published_at"]),
                    },
                    "snapshot_id": str(row["snapshot_id"]),
                    "release_owner": str(row["release_owner"]),
                }
            )
        return out

    def publication_source_proofs(self, releases: set[tuple[str, str]], *,
                                  connection: Any = None) -> dict[tuple[str, str], dict[str, Any]]:
        """Read immutable source proof by exact release and snapshot."""
        if not releases:
            return {}
        release_ids, snapshot_ids = map(list, zip(*sorted(releases), strict=True))
        try:
            with (nullcontext(connection) if connection is not None else self._connect()) as con:
                rows = con.execute(
                    """
                    SELECT DISTINCT q.release_id, s.snapshot_id, s.source_locator,
                                    s.source_checksum AS source_sha256,
                                    e.details->>'release_scope' AS release_scope,
                                    e.details->'object_release' AS object_release
                    FROM unnest(%s::text[], %s::text[]) AS q(release_id, snapshot_id)
                    JOIN source_snapshots s ON s.snapshot_id=q.snapshot_id
                    JOIN publication_releases r ON r.release_id=q.release_id
                    JOIN audit_events e ON e.entity_type='release'
                        AND e.entity_id=q.release_id
                        AND e.event_type='release_published'
                        AND e.details->>'snapshot_id'=s.snapshot_id
                        AND e.details->>'source_locator'=s.source_locator
                        AND e.details->>'source_sha256'=s.source_checksum
                    """,
                    (release_ids, snapshot_ids),
                ).fetchall()
        except CanonicalPublicationStoreError:
            raise
        except Exception as exc:
            raise CanonicalPublicationStoreError("canonical_postgres_read_failed") from exc
        return {(row["release_id"], row["snapshot_id"]): row for row in rows}

    def active_publication_catalog(self) -> list[dict[str, Any]]:
        """Group the serving view by exact source and release without loading content."""
        try:
            with self._connect() as con:
                rows = con.execute("""
                    SELECT s.snapshot_id, p.release_id, p.release_version,
                           MAX(p.published_at) AS published_at, COUNT(*) AS object_count
                    FROM published_knowledge_objects p
                    JOIN canonical_object_sources s USING (object_id, object_version)
                    GROUP BY s.snapshot_id, p.release_id, p.release_version
                    ORDER BY published_at DESC, p.release_id, s.snapshot_id
                """).fetchall()
        except CanonicalPublicationStoreError:
            raise
        except Exception as exc:
            raise CanonicalPublicationStoreError("canonical_postgres_read_failed") from exc
        return [{**row, "published_at": _timestamp_text(row["published_at"])} for row in rows]

    def active_release_items(self, release_id: str, *, limit: int = 2048) -> list[dict[str, str]]:
        """Compact bounded registry membership for a diagnostic release read."""
        if not release_id or not 1 <= limit <= 2048:
            raise CanonicalPublicationStoreError("canonical_release_selector_invalid")
        try:
            with self._connect() as con:
                rows = con.execute(
                    """
                    SELECT r.object_id, r.object_version, c.content_hash
                    FROM publication_registry r
                    JOIN canonical_object_versions c
                      ON c.object_id=r.object_id AND c.object_version=r.object_version
                    WHERE r.release_id=%s AND r.state='active'
                    ORDER BY r.object_id, r.object_version
                    LIMIT %s
                    """, (release_id, limit + 1),
                ).fetchall()
        except CanonicalPublicationStoreError:
            raise
        except Exception as exc:
            raise CanonicalPublicationStoreError("canonical_postgres_read_failed") from exc
        if len(rows) > limit:
            raise CanonicalPublicationStoreError("canonical_release_items_limit_exceeded")
        return [{key: str(row[key]) for key in ("object_id", "object_version", "content_hash")} for row in rows]

    def release_for_snapshot(self, snapshot_id: str, *, object_release_id: str = "") -> dict[str, Any] | None:
        """Read a document release or an explicitly selected knowledge-object release."""
        if not snapshot_id:
            raise CanonicalPublicationStoreError("canonical_snapshot_id_required")
        try:
            scoped = _RELEASE_READER.get()
            reader = scoped[1] if scoped is not None and scoped[0] is self else self._connect
            with reader() as con:
                release = con.execute(
                    """
                    SELECT rel.release_id,
                           rel.release_version,
                           rel.release_owner,
                           rel.published_at,
                           ev.details
                    FROM audit_events ev
                    JOIN publication_releases rel ON rel.release_id=ev.entity_id
                    WHERE ev.entity_type='release'
                      AND ev.event_type='release_published'
                      AND ev.details->>'snapshot_id'=%s
                      AND COALESCE(ev.details->>'release_scope','document')=%s
                      AND (%s='' OR rel.release_id=%s)
                    ORDER BY rel.published_at DESC
                    LIMIT 1
                    """,
                    (snapshot_id, "knowledge_object" if object_release_id else "document",
                     object_release_id, object_release_id),
                ).fetchone()
                if not release:
                    return None
                withdrawal = None
                if object_release_id:
                    withdrawal = con.execute(
                        """
                        SELECT event_at, details->>'reason' AS reason FROM audit_events
                        WHERE entity_type='release' AND entity_id=%s AND event_type='release_withdrawn'
                        """, (object_release_id,),
                    ).fetchone()
                items = con.execute(
                    """
                    SELECT i.object_id,
                           i.object_version,
                           i.content_hash,
                           c.canonical_json
                    FROM publication_release_items i
                    JOIN canonical_object_versions c
                      ON c.object_id=i.object_id AND c.object_version=i.object_version
                    WHERE i.release_id=%s
                    ORDER BY i.object_id, i.object_version
                    """,
                    (release["release_id"],),
                ).fetchall()
        except CanonicalPublicationStoreError:
            raise
        except Exception as exc:
            raise CanonicalPublicationStoreError("canonical_postgres_read_failed") from exc

        details = _json_mapping(release["details"])
        objects: list[dict[str, Any]] = []
        for row in items:
            obj = _json_mapping(row["canonical_json"])
            actual = compute_canonical_object_hash(obj)
            if actual != str(row["content_hash"]):
                raise CanonicalPublicationStoreError("canonical_authority_hash_mismatch")
            provenance = obj.get("provenance") or {}
            objects.append(
                {
                    "object_id": str(row["object_id"]),
                    "object_version": str(row["object_version"]),
                    "canonical_object_hash": str(provenance.get("canonical_object_hash") or actual),
                    "content_hash": str(row["content_hash"]),
                    "confirmed_object_type": obj.get("confirmed_object_type"),
                }
            )
        if not objects:
            raise CanonicalPublicationStoreError("canonical_release_items_missing")
        predecessor = ((details.get("object_release") or {}).get("package") or {}).get("predecessor")
        return {
            "release_id": str(release["release_id"]),
            "release_version": str(release["release_version"]),
            "release_owner": str(release["release_owner"]),
            "published_at": _timestamp_text(release["published_at"]),
            "snapshot_id": str(details.get("snapshot_id") or ""),
            "source_sha256": str(details.get("source_sha256") or ""),
            "source_locator": str(details.get("source_locator") or ""),
            "logical_document_id": str(details.get("logical_document_id") or ""),
            "working_revision_id": str(details.get("working_revision_id") or ""),
            "objects": objects,
            **({"predecessor": predecessor} if predecessor else {}),
            **({"withdrawal": {"withdrawn_at": _timestamp_text(withdrawal["event_at"]),
                              "reason": withdrawal["reason"]}} if withdrawal else {}),
            **({"decision_graph_release": details["decision_graph_release"]} if "decision_graph_release" in details else {}),
        }
