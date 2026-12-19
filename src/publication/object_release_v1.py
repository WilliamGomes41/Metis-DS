"""Explicit release and replacement of exact knowledge-object versions."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from psycopg.conninfo import conninfo_to_dict

from src.integrity_kernel import compute_canonical_object_hash, stable_hash
from src.knowledge_relations_v1 import confirmed_semantic_relations_for_serving
from src.console_error import ConsoleError
from src.publication.canonical_publication_postgres_v1 import (
    CanonicalPublicationStoreError, INTERNAL_OBJECT_CHANNEL, PRODUCTION_OBJECT_CHANNEL,
)
from src.publication.publication_readiness_v1 import PublicationReadinessMixin, _publication_object_rows
from src.retrieval.retrieval_projection_v2 import build_projection
from src.review.knowledge_object_state_v1 import is_definitively_approved
from src.review.ko_transitions_v1 import recorded_not_applicable
from src.review.revision_workflow import current_revisions, lineage_evidence
from src.review.review_duty_v1 import review_duties, review_repair_duties
from src.vorming.source_reference_primitives_v1 import links_of
from src.vorming.knowledge_materialisation_v1 import source_reconstruction_scope
from src.vorming.source_bound_fields_v2 import CONTEXT_KEY
from src.vorming.source_containers_v1 import source_accountability
from src.workflows.workflow_transaction_v1 import workflow_transaction

SOURCE_FIELDS = ("license", "author", "persistent_id")
SELECTION_FIELDS = ("snapshot_id", "working_revision_id", "object_id", "object_version",
                    "content_hash", "package_hash", "channel", "confirmation_id")
_HEX = re.compile(r"[0-9a-f]{64}")


def configure_pilot(console, raw: str, *, running_in_azure: bool) -> None:
    if not raw:
        return
    config = console.canonical_publication_store.config
    if running_in_azure or not config.dsn or config.dsn != console.workflow_document_store.config.dsn:
        raise ValueError("object_release_requires_isolated_postgres")
    options = conninfo_to_dict(config.dsn)
    host = options.get("host", "")
    unix_socket = host.startswith("/") and "," not in host
    if ((host not in {"127.0.0.1", "::1"} and not unix_socket)
            or options.get("hostaddr") or options.get("service")):
        raise ValueError("object_release_requires_isolated_postgres")
    with console.canonical_publication_store._connect() as con:
        identity = con.execute(
            "SELECT current_database() AS database, host(inet_server_addr()) AS address"
        ).fetchone()
    if (identity["address"] not in ({None} if unix_socket else {"127.0.0.1", "::1"})
            or not re.fullmatch(r"metis_(?:test_[a-z0-9_]+|718_[0-9a-f]{32})", identity["database"])):
        raise ValueError("object_release_requires_isolated_postgres")
    _configure_sources(console, raw, channel=INTERNAL_OBJECT_CHANNEL)


def configure_production(console, raw: str, *, running_in_azure: bool) -> None:
    canonical = console.canonical_publication_store.config
    workflow = console.workflow_document_store.config
    coordinates = ("host", "database", "user", "dsn")
    if (not running_in_azure or console.immutable_source_store is None
            or any(getattr(canonical, key, "") != getattr(workflow, key, "") for key in coordinates)):
        raise ValueError("object_release_requires_azure_publication_authority")
    _configure_sources(console, raw, channel=PRODUCTION_OBJECT_CHANNEL)


def _configure_sources(console, raw: str, *, channel: str) -> None:
    sources = json.loads(raw)
    if not isinstance(sources, dict) or not sources or any(
        not _HEX.fullmatch(digest) or not isinstance(package, dict)
        or set(package) != set(SOURCE_FIELDS)
        or any(not isinstance(value, str) or not value.strip() for value in package.values())
        for digest, package in sources.items()
    ):
        raise ValueError("object_release_source_catalog_invalid")
    console.object_release_sources = sources
    console.object_release_channel = channel


def _dependency_selectors(obj: dict) -> set[tuple[str, str]]:
    return {(str(row.get("target_object_id") or ""), str(row.get("target_object_version") or ""))
            for row in confirmed_semantic_relations_for_serving(obj)}


def _dependency_package(store, obj: dict, *, channel: str, planned=None) -> list[dict]:
    pending = _dependency_selectors(obj)
    resolved: dict[tuple[str, str], dict] = {}
    while pending:
        batch = {key: planned[key] for key in pending if planned and key in planned}
        batch.update(store.active_object_release_dependencies(pending - batch.keys(), channel=channel))
        if set(batch) != pending:
            raise ConsoleError("object_release_dependency_unavailable")
        resolved.update(batch)
        pending = set().union(*(
            _dependency_selectors(item["envelope"]["knowledge_object"]) for item in batch.values()
        )) - resolved.keys()
    return [resolved[key] for key in sorted(resolved)]


def preview_envelope(obj: dict, *, release_id: str = "preview", release_version: str = "preview") -> dict:
    """Supply the required projection time only for the in-memory dependency check."""
    return {"knowledge_object": obj, "publication": {
        "release_id": release_id, "release_version": release_version,
        "published_at": "2000-01-01T00:00:00+00:00",
    }}


@source_reconstruction_scope(reuse_existing=True)
def _prepare(console, snapshot_id: str, object_id: str, *, expected_release_id: str = "",
             inputs=None, planned=None) -> tuple[dict, dict, dict, dict | None]:
    if inputs is None:
        inputs = PublicationReadinessMixin._publication_readiness_inputs(console, snapshot_id)
    envelope = inputs["envelope"]
    objects, bindings = inputs["objects"], inputs["bindings"]
    review_path, fragments = inputs["review_path"], inputs["fragments"]
    declaration = console.object_release_sources.get(envelope.get("sha256"))
    if not declaration:
        raise ConsoleError("object_release_source_package_missing")
    if envelope.get("decision_graph") or not fragments or not envelope.get("working_revision_id"):
        raise ConsoleError("object_release_package_incomplete")
    obj = next((row for row in objects if row.get("object_id") == object_id), None)
    if obj is None or obj.get("parent_object_id") or not obj.get("object_version"):
        raise ConsoleError("object_release_package_incomplete")

    gate = console.technical_publication_readiness(
        snapshot_id=snapshot_id, envelope=envelope, objects=objects, bindings=bindings,
        fragments=fragments, object_id=object_id,
    )
    if not gate["publish_allowed"] or gate["publishable_object_ids"] != [object_id]:
        code = "object_release_source_integrity_failed" if gate["g2"] != "PASS" else "object_release_readiness_failed"
        raise ConsoleError(code)
    rows = _publication_object_rows(
        inputs, duties=review_duties(objects, review_path=review_path, bindings=bindings, fragments=fragments),
        source_projection=source_accountability(objects, review_path=review_path, bindings=bindings, fragments=fragments),
        repair_duties=review_repair_duties(objects, review_path=review_path),
        conflict_ids=gate.get("disposition_conflict_object_ids") or (),
    )
    row = next((item for item in rows if item["object_id"] == object_id), {})
    if not is_definitively_approved(row) or row.get("blockers"):
        raise ConsoleError("object_release_readiness_failed")
    exact = [binding for binding in bindings if binding.get("object_id") == object_id
             and binding.get("valid") and binding.get("decision") == "approve"]
    relations = confirmed_semantic_relations_for_serving(obj)
    literal = links_of(obj)
    source_bound = (obj.get("metadata") or {}).get(CONTEXT_KEY) or {}
    evidence_absent = recorded_not_applicable(obj, exact)
    if not (relations or literal or source_bound.get("entries") or evidence_absent):
        raise ConsoleError("object_release_reviewed_context_missing")

    dependency_options = {"planned": planned} if planned else {}
    dependencies = _dependency_package(console.canonical_publication_store, obj,
                                       channel=console.object_release_channel, **dependency_options)
    projected, blocked = build_projection([
        preview_envelope(obj),
        *(dependency["envelope"] for dependency in dependencies),
    ])
    if blocked or not any(item["metadata"]["object_id"] == object_id for item in projected):
        raise ConsoleError("object_release_projection_failed")
    package = {
        "source": {**declaration, "source_locator": envelope["immutable_storage_locator"],
                   "source_sha256": envelope["sha256"]},
        "context": {"relations": relations, "literal": literal, "source_bound": source_bound,
                    "supporting_evidence_not_applicable": evidence_absent},
        "dependencies": [dependency["binding"] for dependency in dependencies],
        "approvals": sorted(exact, key=stable_hash),
    }
    predecessor = None
    if expected_release_id:
        predecessor = console.canonical_publication_store.object_replacement_predecessor(
            logical_document_id=envelope["logical_document_id"], release_id=expected_release_id,
            channel=console.object_release_channel,
        )
        if predecessor["snapshot_id"] == snapshot_id:
            _require_reviewed_successor(console, snapshot_id, obj, predecessor)
        elif predecessor["snapshot_id"] not in predecessor_snapshots(console, envelope):
            raise ConsoleError("object_replacement_lineage_missing")
        if any(dependency["release_id"] == expected_release_id for dependency in package["dependencies"]):
            raise ConsoleError("object_replacement_depends_on_predecessor")
        package["predecessor"] = {key: predecessor[key] for key in
                                  ("release_id", "object_id", "object_version", "content_hash",
                                   "snapshot_id", "object_lineage_id")}
    return envelope, obj, package, predecessor


def predecessor_snapshots(console, envelope) -> dict[str, str]:
    """Follow the registered source-version chain, never text or object similarity."""
    logical_id = envelope["logical_document_id"]
    seen = {envelope["snapshot_id"]}
    ancestors = {}
    while parent := envelope.get("replaces_snapshot_id"):
        if parent in seen:
            break
        seen.add(parent)
        envelope = console._envelope(parent)
        if envelope["logical_document_id"] != logical_id:
            break
        ancestors[parent] = envelope["version"]
    return ancestors


def _require_reviewed_successor(console, snapshot_id, obj, predecessor):
    if predecessor["object_id"] != obj["object_id"]:
        raise ConsoleError("object_replacement_lineage_missing")
    history = [row for row in console.workflow_document_store.list_document_objects(snapshot_id)
               if row["object_id"] == obj["object_id"]]
    try:
        current = current_revisions(history, snapshot_id=snapshot_id)
    except ValueError as exc:
        raise ConsoleError("object_replacement_lineage_missing") from exc
    if current and compute_canonical_object_hash(current[0]) == compute_canonical_object_hash(obj):
        for row in reversed(history):
            edge = lineage_evidence(row)
            if not edge:
                break
            if (edge["previous_object_version"], edge["previous_canonical_object_hash"]) == (
                predecessor["object_version"], predecessor["content_hash"],
            ):
                return
    raise ConsoleError("object_replacement_lineage_missing")


def _selection(envelope: dict, obj: dict, package: dict, *, channel: str) -> dict[str, str]:
    return {
        "snapshot_id": envelope["snapshot_id"], "working_revision_id": envelope["working_revision_id"],
        "object_id": obj["object_id"], "object_version": obj["object_version"],
        "content_hash": compute_canonical_object_hash(obj), "package_hash": stable_hash(package),
        "channel": channel,
        **({"expected_release_id": package["predecessor"]["release_id"]} if "predecessor" in package else {}),
    }


def preview(console, *, actor_id: str, snapshot_id: str, object_id: str,
            expected_release_id: str = "") -> dict[str, Any]:
    console._require_role(actor_id, "publisher", current=True)
    if not getattr(console, "object_release_sources", None):
        raise ConsoleError("object_release_disabled")
    try:
        envelope, obj, package, predecessor = _prepare(
            console, snapshot_id, object_id, expected_release_id=expected_release_id,
        )
    except CanonicalPublicationStoreError as exc:
        raise ConsoleError(str(exc)) from exc
    if predecessor:
        predecessor = {"text": predecessor["text"], "object_type": predecessor["object_type"],
                       **package["predecessor"],
                       "source_version": console._envelope(predecessor["snapshot_id"])["version"]}
    return {"selection": {**_selection(envelope, obj, package, channel=console.object_release_channel), "confirmation_id": str(uuid4())},
            "source": package["source"], "source_version": envelope["version"], "text": obj["content"]["clean_text"],
            "object_type": obj["confirmed_object_type"],
            "release_context": package["context"], "dependencies": package["dependencies"],
            **({"predecessor": predecessor} if predecessor else {})}


def publish(console, *, actor_id: str, selection: dict[str, str]) -> str:
    if not getattr(console, "object_release_sources", None):
        raise ConsoleError("object_release_disabled")
    fields = {*SELECTION_FIELDS}
    if "expected_release_id" in selection:
        fields.add("expected_release_id")
    if (set(selection) != fields or any(not value or len(value) > 160 for value in selection.values())
            or selection["channel"] != console.object_release_channel or not _HEX.fullmatch(selection["content_hash"])
            or not _HEX.fullmatch(selection["package_hash"])):
        raise ConsoleError("object_release_confirmation_invalid")
    try:
        identity = UUID(selection["confirmation_id"])
    except ValueError as exc:
        raise ConsoleError("object_release_confirmation_invalid") from exc
    if str(identity) != selection["confirmation_id"] or identity.version != 4:
        raise ConsoleError("object_release_confirmation_invalid")

    store = console.canonical_publication_store
    reviews = console.workflow_review_store
    snapshot_id = selection["snapshot_id"]
    release_id = f"release-ko-{identity.hex}"
    evidence_selection = {**selection, "actor_id": actor_id}
    try:
        with console._store_write_lock(), workflow_transaction(reviews) as con:
            reviews._lock_authorizations(con)
            account = console._require_role(actor_id, "publisher", current=True, key_share=True)
            receipt = store.object_release_receipt(release_id, evidence_selection)
            if receipt:
                return receipt
            document = con.execute(
                "SELECT snapshot_id FROM workflow.documents WHERE snapshot_id=%s FOR UPDATE",
                (snapshot_id,),
            ).fetchone()
            if document is None:
                raise ConsoleError("object_release_selection_changed")
            console._reload_store_locked()
            envelope, obj, package, _ = _prepare(
                console, snapshot_id, selection["object_id"],
                expected_release_id=selection.get("expected_release_id", ""),
            )
            if _selection(envelope, obj, package, channel=console.object_release_channel) != {
                key: value for key, value in selection.items() if key != "confirmation_id"
            }:
                raise ConsoleError("object_release_selection_changed")
            store.persist_published_release(
                logical_document_id=envelope["logical_document_id"],
                working_revision_id=envelope["working_revision_id"], snapshot_id=snapshot_id,
                release_id=release_id, release_version=f"{envelope['version']}-{identity.hex[-8:]}",
                release_owner=account["username"], objects=[obj],
                published_at=datetime.now(timezone.utc).isoformat(timespec="microseconds"),
                source_sha256=envelope["sha256"], source_locator=envelope["immutable_storage_locator"],
                object_release={"selection": evidence_selection, "package": package,
                                "object_lineage_id": (package.get("predecessor") or {}).get(
                                    "object_lineage_id", obj["object_id"],
                                )},
            )
            return release_id
    except CanonicalPublicationStoreError as exc:
        raise ConsoleError(str(exc)) from exc


def withdraw(console, *, actor_id: str, snapshot_id: str, object_id: str, object_version: str,
             release_id: str, reason: str) -> str:
    if not getattr(console, "object_release_sources", None):
        raise ConsoleError("object_release_disabled")
    if (not all((snapshot_id, object_id, object_version, release_id, reason.strip()))
            or len(reason) > 2048):
        raise ConsoleError("object_withdrawal_confirmation_invalid")
    reviews = console.workflow_review_store
    try:
        with console._store_write_lock(), workflow_transaction(reviews) as con:
            reviews._lock_authorizations(con)
            account = console._require_role(actor_id, "publisher", current=True, key_share=True)
            row = con.execute(
                "SELECT logical_document_id FROM workflow.documents WHERE snapshot_id=%s FOR UPDATE",
                (snapshot_id,),
            ).fetchone()
            if row is None:
                raise ConsoleError("canonical_expected_release_changed")
            return console.canonical_publication_store.withdraw_object_release(
                snapshot_id=snapshot_id, logical_document_id=row["logical_document_id"],
                object_id=object_id, object_version=object_version, release_id=release_id,
                channel=console.object_release_channel, actor=account["username"], actor_id=actor_id,
                reason=reason, withdrawn_at=datetime.now(timezone.utc).isoformat(timespec="microseconds"),
            )
    except CanonicalPublicationStoreError as exc:
        code, _, details = str(exc).partition(":")
        raise ConsoleError(code, details) from exc
