"""Console startup and offline release checks share this dependency-free policy."""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any, Mapping
from urllib.parse import urlsplit
from uuid import UUID

from src.deploy_identity_v1 import PRODUCTION_APP, TEST_APP, assert_deploy_allowed


def local_auth_enabled(settings: Mapping[str, str]) -> bool:
    # App Service supplies the site. Deploy job variables need not be runtime
    # settings, but when declared they must agree with that site.
    site = settings.get("WEBSITE_SITE_NAME")
    environment = settings.get("METIS_DEPLOY_ENVIRONMENT", "").strip().lower()
    if site is not None:
        expected = {PRODUCTION_APP: "production", TEST_APP: "test"}.get(site.strip())
        if not expected or ("METIS_DEPLOY_ENVIRONMENT" in settings and environment != expected):
            raise ValueError("console_deploy_environment_invalid")
        if "WEBSITE_HOSTNAME" in settings:
            # App Service default hostname, including the unique regional form.
            hostname = settings["WEBSITE_HOSTNAME"].lower()
            test_host = re.fullmatch(
                rf"{re.escape(TEST_APP)}(?:-[a-z0-9]+[.][a-z0-9-]+)?[.]azurewebsites[.]net", hostname
            )
            if (expected == "test") != bool(test_host):
                raise ValueError("console_deploy_environment_invalid")
        environment = expected
    elif "WEBSITE_INSTANCE_ID" in settings or "WEBSITE_HOSTNAME" in settings:
        raise ValueError("console_deploy_environment_required")
    elif "METIS_DEPLOY_ENVIRONMENT" in settings and environment not in {"development", "test", "production"}:
        raise ValueError("console_deploy_environment_invalid")
    if "METIS_DEPLOY_IDENTITY" in settings:
        assert_deploy_allowed(environment=environment, identity=settings["METIS_DEPLOY_IDENTITY"],
                              target_app=site or "")
    mode = settings.get("METIS_CONSOLE_AUTH", "").strip().lower()
    if mode == "entra":
        return False
    if mode == "local" and environment in {"development", "test"}:
        return True
    raise ValueError("console_auth_mode_invalid_or_entra_required")


def _uuid(value: Any) -> str:
    return str(UUID(str(value)))


def _unique_bindings(pairs):
    bindings = dict(pairs)
    if len(bindings) != len(pairs):
        raise ValueError()
    return bindings


@dataclass(frozen=True)
class EntraConfig:
    tenant_id: str
    client_id: str
    client_secret: str = field(repr=False)
    origin: str = ""
    bindings: dict[str, str] = field(default_factory=dict)

    @property
    def authority(self) -> str:
        return f"https://login.microsoftonline.com/{self.tenant_id}"

    @property
    def redirect_uri(self) -> str:
        return self.origin + "/auth/microsoft/callback"

    @classmethod
    def from_environ(cls, origin: str | None) -> EntraConfig | None:
        config = cls.from_settings(origin, os.environ)
        if config and config.client_secret.lower().startswith("@microsoft.keyvault("):
            raise ValueError("entra_secret_reference_unresolved")
        return config

    @classmethod
    def from_settings(cls, origin: str | None, settings: Mapping[str, str]) -> EntraConfig | None:
        if local_auth_enabled(settings):
            return None
        try:
            parsed = urlsplit(origin or "")
            if (parsed.scheme != "https" or not parsed.hostname or "@" in parsed.netloc
                    or parsed.port == 0 or any(c.isspace() for c in parsed.netloc)
                    or parsed.path not in {"", "/"} or parsed.query or parsed.fragment):
                raise ValueError()
            bindings = json.loads(settings.get("METIS_ENTRA_ACCOUNT_BINDINGS_JSON", "{}"),
                                  object_pairs_hook=_unique_bindings)
            if not isinstance(bindings, dict) or any(not isinstance(v, str) or not v.strip() for v in bindings.values()):
                raise ValueError()
            raw_count = len(bindings)
            bindings = {_uuid(k): v for k, v in bindings.items()}
            if len(bindings) != raw_count or len(set(bindings.values())) != len(bindings):
                raise ValueError()
            secret = settings["METIS_ENTRA_CLIENT_SECRET"].strip()
            if not secret:
                raise ValueError()
            return cls(_uuid(settings["METIS_ENTRA_TENANT_ID"]), _uuid(settings["METIS_ENTRA_CLIENT_ID"]),
                       secret, f"https://{parsed.netloc.lower()}", bindings)
        except (KeyError, ValueError, TypeError):
            raise ValueError("entra_configuration_invalid") from None
