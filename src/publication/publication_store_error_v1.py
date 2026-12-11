"""Failure shared by canonical publication storage and verified reference reads."""
from __future__ import annotations




class CanonicalPublicationStoreError(RuntimeError):
    """Fail-closed durable publication error."""
