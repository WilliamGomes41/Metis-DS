"""Read-only product release projection from the running package, never main.

Release metadata is build configuration, not document/publication domain state.
The commit remains the technical evidence identity; a product version never
replaces it in stored diagnostics or historical reports.
"""
from __future__ import annotations

from datetime import date
import json
from pathlib import Path
import re

if __package__:
    from .deployment_identity_v1 import read_deployed_commit
else:  # Standalone Azure package builder.
    from deployment_identity_v1 import read_deployed_commit

ROOT = Path(__file__).resolve().parents[1]
BUILD_FILE = "config/console_build.json"
RELEASE_FILE = "config/console_release.json"


def release_definition(root: Path | None = None) -> dict:
    root = root or ROOT
    data = json.loads((root / RELEASE_FILE).read_text(encoding="utf-8"))
    if (not isinstance(data, dict)
            or not isinstance(data.get("changes"), list) or not data["changes"]
            or any(not isinstance(item, str) or not item.strip() for item in data["changes"])):
        raise ValueError("console_release_invalid")
    if set(data) == {"generation", "release", "changes"}:
        # Exact pre-2.0 schema for rebuilding archived releases.
        if (type(data["generation"]) is not int or data["generation"] != 1
                or type(data["release"]) is not int or data["release"] < 0):
            raise ValueError("console_release_invalid")
    else:
        if (set(data) != {"version", "release_date", "changes"}
                or not isinstance(data["version"], str)
                or not re.fullmatch(r"[1-9][0-9]*\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", data["version"])):
            raise ValueError("console_release_invalid")
        issued = data["release_date"]
        if issued is not None and (not isinstance(issued, str) or date.fromisoformat(issued).isoformat() != issued):
            raise ValueError("console_release_date_invalid")
    return data


def console_release(root: Path | None = None) -> dict:
    """Missing/inconsistent build evidence must not invent a deployed version."""
    root = root or ROOT
    try:
        definition = release_definition(root)
    except (OSError, ValueError, TypeError):
        return {"version": None, "label": "Versie niet beschikbaar", "changes": []}
    result = {"version": None, "label": "Ontwikkelversie", "changes": definition["changes"]}
    try:
        build = json.loads((root / BUILD_FILE).read_text(encoding="utf-8"))
        marker = read_deployed_commit(marker=root / "config/deployed_commit.txt")
        if (not isinstance(build, dict) or not isinstance(build.get("version"), str)
                or marker is None or build.get("commit") != marker):
            raise ValueError("console_build_invalid")
        if "generation" in definition:
            prefix = f'{definition["generation"]}.{definition["release"]}.'
            if not re.fullmatch(re.escape(prefix) + r"[1-9][0-9]*", build["version"]):
                raise ValueError("console_build_invalid")
            return {**result, "version": build["version"], "label": f'Versie {build["version"]}'}
        if (build["version"] != definition["version"]
                or type(build.get("build")) is not int or build["build"] < 1):
            raise ValueError("console_build_invalid")
        return {**result, "version": build["version"], "label": f'Metis {build["version"]}',
                "build": build["build"], "commit": marker, "release_date": definition["release_date"]}
    except (OSError, ValueError, TypeError):
        if (root / BUILD_FILE).exists() or (root / "config/deployed_commit.txt").exists():
            result["label"] = "Versie niet beschikbaar"
        return result
