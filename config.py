"""Configuration loading for Artifactory uploader."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _require(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ValueError(f"Missing required environment variable: {name}")
    return value


def _to_bool(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    artifactory_base_url: str
    artifactory_token: str
    source_repo: str
    target_repo: str
    request_timeout_seconds: int
    log_level: str
    verify_tls: bool
    promotion_property_key: str
    promotion_property_value: str
    aql_batch_limit: int

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            artifactory_base_url=_require("ARTIFACTORY_BASE_URL").rstrip("/"),
            artifactory_token=_require("ARTIFACTORY_TOKEN"),
            source_repo=os.getenv("SOURCE_REPO", "dev-upload-local").strip(),
            target_repo=os.getenv("TARGET_REPO", "dev-prod-local").strip(),
            request_timeout_seconds=int(os.getenv("REQUEST_TIMEOUT_SECONDS", "30")),
            log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper(),
            verify_tls=_to_bool(os.getenv("VERIFY_TLS", "true")),
            promotion_property_key=os.getenv("PROMOTION_PROPERTY_KEY", "promoted").strip(),
            promotion_property_value=os.getenv("PROMOTION_PROPERTY_VALUE", "true").strip(),
            aql_batch_limit=int(os.getenv("AQL_BATCH_LIMIT", "100")),
        )


def get_settings() -> Settings:
    return Settings.from_env()
