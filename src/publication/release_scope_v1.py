"""Interpret immutable publication evidence identically on write, read and recovery."""
from collections.abc import Mapping
from uuid import UUID

from src.integrity_kernel import stable_hash

INTERNAL_OBJECT_CHANNEL = "internal_test"
PRODUCTION_OBJECT_CHANNEL = "production"
OBJECT_RELEASE_CHANNELS = frozenset({INTERNAL_OBJECT_CHANNEL, PRODUCTION_OBJECT_CHANNEL})


def _complete(row, fields):
    return isinstance(row, Mapping) and all(
        isinstance(row.get(key), str) and row[key].strip() for key in fields
    )


def document_evidence(release_id, details):
    """Only a missing discriminator with no object markers permits a legacy document."""
    return (details.get("release_scope", "document") == "document"
            and "object_release" not in details and not release_id.startswith("release-ko-"))


def release_scope(release_id, details, items):
    """Return None for ambiguous evidence. Only absence admits legacy documents."""
    if (not items or not _complete(details, ("snapshot_id",))
            or ("item_count" in details and (type(details["item_count"]) is not int or details["item_count"] != len(items)))):
        return None
    scope = details.get("release_scope", "document")
    if scope == "document":
        if document_evidence(release_id, details):
            return scope
        return None
    if (scope != "knowledge_object" or details.get("item_count") != 1 or "decision_graph_release" in details
            or not _complete(details, ("logical_document_id", "working_revision_id", "source_sha256", "source_locator"))):
        return None
    proof = details.get("object_release")
    if not _complete(proof, ("object_lineage_id",)):
        return None
    selection = proof.get("selection")
    package = proof.get("package")
    if (not _complete(selection, ("object_id", "object_version", "content_hash", "confirmation_id", "actor_id"))
            or not isinstance(package, Mapping)):
        return None
    try:
        confirmation = UUID(selection["confirmation_id"])
    except ValueError:
        return None
    source = package.get("source")
    dependencies = package.get("dependencies")
    if (release_id != "release-ko-" + confirmation.hex
            or selection.get("channel") not in (INTERNAL_OBJECT_CHANNEL, PRODUCTION_OBJECT_CHANNEL)
            or selection.get("snapshot_id") != details["snapshot_id"]
            or selection.get("working_revision_id") != details["working_revision_id"]
            or items != {(selection["object_id"], selection["object_version"], selection["content_hash"])}
            or not _complete(source, ("license", "author", "persistent_id"))
            or source.get("source_sha256") != details["source_sha256"]
            or source.get("source_locator") != details["source_locator"]
            or selection.get("package_hash") != stable_hash(package)
            or not isinstance(package.get("context"), Mapping)
            or not isinstance(package["context"].get("supporting_evidence_not_applicable"), bool)
            or not isinstance(package.get("approvals"), list) or not package["approvals"]
            or not isinstance(dependencies, list)
            or any(not _complete(d, ("release_id", "object_id", "object_version", "content_hash",
                                     "source_checksum", "snapshot_id")) for d in dependencies)):
        return None
    if "predecessor" in package or "expected_release_id" in selection:
        prior = package.get("predecessor")
        if (not _complete(prior, ("release_id", "object_id", "object_version", "object_lineage_id",
                                  "content_hash", "snapshot_id"))
                or prior["release_id"] != selection.get("expected_release_id")
                or prior["release_id"] == release_id
                or prior["object_lineage_id"] != proof["object_lineage_id"]
                or (prior["object_id"], prior["object_version"]) == (selection["object_id"], selection["object_version"])
                or any(d["release_id"] == prior["release_id"] for d in dependencies)):
            return None
    elif proof["object_lineage_id"] != selection["object_id"]:
        return None
    return scope


def object_link_errors(proofs, active):
    """Bind references to verified historical proofs. Only active dependencies must remain live."""
    for rid, details in proofs.items():
        proof = details["object_release"]
        package = proof["package"]
        prior = package.get("predecessor")
        for link in ([prior] if prior else []) + package["dependencies"]:
            target_id = link["release_id"]
            target = proofs.get(target_id)
            if target is None or target_id == rid:
                yield f"release_link_invalid:{rid}:{target_id}"
                continue
            other = target["object_release"]
            selection = other["selection"]
            if (any(selection[key] != link[key] for key in ("object_id", "object_version", "content_hash", "snapshot_id"))
                    or selection["channel"] != proof["selection"]["channel"]):
                yield f"release_link_invalid:{rid}:{target_id}"
            elif link is prior:
                if (target_id in active or target["logical_document_id"] != details["logical_document_id"]
                        or other["object_lineage_id"] != link["object_lineage_id"]):
                    yield f"release_predecessor_invalid:{rid}:{target_id}"
            elif (target["source_sha256"] != link["source_checksum"]
                  or rid in active and target_id not in active):
                yield f"release_dependency_invalid:{rid}:{target_id}"


def active_scope_errors(active_details):
    """A snapshot or document line cannot simultaneously serve both publication modes."""
    scopes = {}
    for rid, details in active_details.items():
        scope = details.get("release_scope", "document")
        for field in ("logical_document_id", "snapshot_id"):
            value = details.get(field)
            if value and (not isinstance(value, str) or scopes.setdefault((field, value), scope) != scope):
                yield f"canonical_active_release_scope_conflict:{rid}"
                break
