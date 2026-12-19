"""Offline production auth check shared by ZIP and container release gates."""
import json
import os
import sys
from typing import Any

from src.console_auth_config import EntraConfig
from src.deploy_identity_v1 import PRODUCTION_APP, DeployIdentityError


def settings_map(rows: Any) -> dict[str, str]:
    if not isinstance(rows, list):
        raise ValueError("release_settings_not_a_list")
    settings = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str):
            raise ValueError("release_settings_row_invalid")
        if row["name"] in settings or not isinstance(row.get("value"), (str, type(None))):
            raise ValueError("release_settings_row_invalid")
        settings[row["name"]] = "" if row.get("value") is None else str(row["value"])
    return settings


def production_auth_valid(settings: dict[str, str]) -> bool:
    # Azure injects the site at runtime, outside the exported app settings.
    if settings.get("WEBSITE_SITE_NAME", PRODUCTION_APP) != PRODUCTION_APP:
        return False
    try:
        return EntraConfig.from_settings(settings.get("CONSOLE_PUBLIC_ORIGIN"),
                                         dict(settings, WEBSITE_SITE_NAME=PRODUCTION_APP)) is not None
    except (DeployIdentityError, ValueError):
        return False


def main() -> int:
    try:
        settings = settings_map(json.load(sys.stdin))
    except (ValueError, OSError):
        return 1
    if (not production_auth_valid(settings)
            or settings["CONSOLE_PUBLIC_ORIGIN"] != os.getenv("EXPECTED_CONSOLE_ORIGIN")):
        print("production_entra_settings_invalid")
        return 2
    print("production_entra_settings_verified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
