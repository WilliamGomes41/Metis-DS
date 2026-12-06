"""Fail-closed source-byte authority checks for REAL Product API serving."""
from __future__ import annotations

from typing import Any

from src.g2_source_store import G2SourceStoreError, is_g2_locator
from src.publication.canonical_publication_postgres_v1 import OBJECT_RELEASE_CHANNELS
from src.integrity_kernel import compute_canonical_object_hash, sha256_bytes, stable_hash


class ProductSourceAuthorityError(RuntimeError):
    """Raised when PostgreSQL publication metadata cannot be proven against Blob."""


def verify_active_publication_sources(
    authority_rows: list[dict[str, Any]],
    *,
    canonical_store: Any,
    source_store: Any,
    release_proofs: dict[tuple[str, str], dict] | None = None,
) -> int:
    """Verify each unique active source snapshot by fresh Blob read-back.

    PostgreSQL decides which object versions/releases are active. Azure Blob
    decides whether the exact source bytes still exist. REAL serving requires
    both authorities to agree; no cached/local file is accepted as fallback.
    An empty active registry has no source bytes to prove.
    """
    if not authority_rows:
        return 0
    if source_store is None:
        raise ProductSourceAuthorityError("product_source_store_required")

    selectors: set[tuple[str, str]] = set()
    for row in authority_rows:
        snapshot_id = str(row.get("snapshot_id") or "").strip()
        release_id = str((row.get("publication") or {}).get("release_id") or "").strip()
        if not snapshot_id:
            raise ProductSourceAuthorityError("product_source_snapshot_missing")
        if not release_id:
            raise ProductSourceAuthorityError("product_source_lineage_missing")
        selectors.add((release_id, snapshot_id))
    if release_proofs is None:
        try:
            release_proofs = canonical_store.publication_source_proofs(selectors)
        except Exception as exc:
            raise ProductSourceAuthorityError("product_source_lineage_unavailable") from exc

    active_by_release = {(row["publication"]["release_id"], row.get("knowledge_object", {}).get("object_id")): row
                         for row in authority_rows}
    for row in authority_rows:
        pub = row["publication"]
        release = release_proofs.get((pub["release_id"], row["snapshot_id"])) or {}
        if release.get("release_scope") != "knowledge_object":
            if pub["release_id"].startswith("release-ko-"):
                raise ProductSourceAuthorityError("product_object_release_proof_missing")
            continue
        proof = release.get("object_release") or {}
        selection = proof.get("selection") or {}
        package = proof.get("package") or {}
        obj = row.get("knowledge_object") or {}
        source = package.get("source") or {}
        if (selection.get("channel") not in OBJECT_RELEASE_CHANNELS or selection.get("snapshot_id") != row["snapshot_id"]
                or selection.get("object_id") != obj.get("object_id")
                or selection.get("object_version") != obj.get("object_version")
                or selection.get("content_hash") != compute_canonical_object_hash(obj)
                or selection.get("package_hash") != stable_hash(package)
                or source.get("source_sha256") != release.get("source_sha256")
                or source.get("source_locator") != release.get("source_locator")
                or not all(source.get(key) for key in ("license", "author", "persistent_id"))):
            raise ProductSourceAuthorityError("product_object_release_proof_invalid")
        for dependency in package.get("dependencies") or []:
            target = active_by_release.get((dependency["release_id"], dependency["object_id"]))
            target_proof = release_proofs.get((dependency["release_id"], dependency["snapshot_id"])) or {}
            target_selection = (target_proof.get("object_release") or {}).get("selection") or {}
            if (not target or target_selection.get("channel") != selection["channel"]
                    or target["snapshot_id"] != dependency["snapshot_id"]
                    or target["knowledge_object"]["object_version"] != dependency["object_version"]
                    or compute_canonical_object_hash(target["knowledge_object"]) != dependency["content_hash"]
                    or (target["knowledge_object"].get("source") or {}).get("source_checksum") != dependency["source_checksum"]):
                raise ProductSourceAuthorityError("product_object_release_dependency_invalid")

    verified: set[tuple[str, str, str]] = set()
    for selector in sorted(selectors):
        release = release_proofs.get(selector)
        if release is None:
            raise ProductSourceAuthorityError("product_source_lineage_missing")
        expected = str(release.get("source_sha256") or "").strip().lower()
        locator = str(release.get("source_locator") or "").strip()
        if len(expected) != 64 or not is_g2_locator(locator):
            raise ProductSourceAuthorityError("product_source_lineage_invalid")
        source = (selector[1], locator, expected)
        if source in verified:
            continue
        try:
            data = source_store.load_verified(locator)
        except (G2SourceStoreError, ValueError, KeyError) as exc:
            raise ProductSourceAuthorityError("product_source_readback_failed") from exc
        except Exception as exc:
            raise ProductSourceAuthorityError("product_source_readback_failed") from exc
        if sha256_bytes(data).lower() != expected:
            raise ProductSourceAuthorityError("product_source_sha256_mismatch")
        verified.add(source)
    return len(verified)
