"""Check the G2 locator and, for full publication checks, verify the stored bytes."""
from src.g2_source_store import G2SourceStoreError, is_g2_locator
from src.integrity_kernel import sha256_bytes


def source_blocker(console, envelope, *, verify_bytes: bool) -> str | None:
    locator = envelope.get("immutable_storage_locator")
    if not is_g2_locator(locator):
        return "blocked_pending_immutable_locator"
    if not verify_bytes:
        return None
    if console.immutable_source_store is None:
        return "g2_source_store_unavailable"
    try:
        source_bytes = console.immutable_source_store.load_verified(str(locator))
        if sha256_bytes(source_bytes) != str(envelope.get("sha256") or ""):
            return "g2_source_checksum_mismatch"
    except (G2SourceStoreError, ValueError):
        return "g2_source_verification_failed"
    return None
