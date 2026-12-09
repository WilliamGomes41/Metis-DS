"""Read the deployment commit from the running package."""
from __future__ import annotations

import re
from pathlib import Path

DEPLOYED_COMMIT_MARKER = Path(__file__).resolve().parents[1] / 'config' / 'deployed_commit.txt'
_COMMIT_RE = re.compile(r'[0-9a-f]{40}')


def read_deployed_commit(marker: Path | None = None) -> str | None:
    """Return the full lowercase package commit when the marker is valid."""
    if marker is None:
        marker = DEPLOYED_COMMIT_MARKER
    try:
        value = marker.read_text(encoding='ascii').strip()
    except (OSError, UnicodeDecodeError):
        return None
    return value if _COMMIT_RE.fullmatch(value) else None
