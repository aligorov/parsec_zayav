from __future__ import annotations

import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

import yaml
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class AppSection(BaseModel):
    name: str = "GK Zayavka Parser"
    version: str = "1.0.0"
    log_level: str = "INFO"
    secrets_dir: str = "/run/secrets"
    storage_dir: str = "/var/lib/gk_zayavka/storage"
    max_upload_mb: int = 35


class DatabaseSection(BaseModel):
    host: str = "postgres"
    port: int = 5432
    name: str = "gk_zayavka"
    user: str = "gk_app"
    pool_size: int = 10
    max_overflow: int = 10


class WorkersSection(BaseModel):
    imap_default_poll_sec: int = 30
    job_poll_sec: int = 2
    max_job_attempts: int = 3
    stale_lock_minutes: int = 15
    ocr_dpi: int = 200


class SecuritySection(BaseModel):
    ui_username: str = "admin"
    token_ttl_minutes: int = 720
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:8080"])


class SecretsBundle(BaseModel):
    """Секреты читаются строго из файлов в secrets_dir (/run/secrets/*), без .env."""

    db_password: str = ""
    imap_password: str = ""
    dadata_api_key: str = ""
    dadata_secret_key: str = ""
    onec_api_key: str = ""
    ui_secret_key: str = "dev-insecure-fallback-change-secret"
    ui_admin_password: str = "admin123"


class BootstrapConfig(BaseModel):
    app: AppSection = Field(default_factory=AppSection)
    database: DatabaseSection = Field(default_factory=DatabaseSection)
    workers: WorkersSection = Field(default_factory=WorkersSection)
    security: SecuritySection = Field(default_factory=SecuritySection)
    secrets: SecretsBundle = Field(default_factory=SecretsBundle)
    database_url_override: str | None = None

    @property
    def database_url(self) -> str:
        if self.database_url_override:
            return self.database_url_override
        pwd = quote_plus(self.secrets.db_password)
        user = quote_plus(self.database.user)
        return (
            f"postgresql+asyncpg://{user}:{pwd}"
            f"@{self.database.host}:{self.database.port}/{self.database.name}"
        )

    @property
    def asyncpg_dsn(self) -> str:
        if self.database_url_override:
            return self.database_url_override.replace("postgresql+asyncpg://", "postgresql://")
        pwd = quote_plus(self.secrets.db_password)
        user = quote_plus(self.database.user)
        return (
            f"postgresql://{user}:{pwd}"
            f"@{self.database.host}:{self.database.port}/{self.database.name}"
        )


def _read_secret_file(secrets_dir: Path, name: str, default: str = "") -> str:
    target = secrets_dir / name
    if not target.is_file():
        return default
    try:
        return target.read_text(encoding="utf-8").strip()
    except OSError as exc:
        logger.warning("Cannot read secret %s: %s", target, exc)
        return default


def load_bootstrap_config(
    config_path: str | Path | None = None,
    secrets_dir: str | Path | None = None,
) -> BootstrapConfig:
    resolved_cfg_path = Path(
        config_path or os.environ.get("CONFIG_PATH", "/app/config.yaml")
    )
    raw: dict[str, Any] = {}
    if resolved_cfg_path.is_file():
        loaded = yaml.safe_load(resolved_cfg_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            raw = loaded

    cfg = BootstrapConfig.model_validate(raw)

    sec_path = Path(secrets_dir or os.environ.get("APP_SECRETS_DIR") or cfg.app.secrets_dir)
    cfg.secrets = SecretsBundle(
        db_password=_read_secret_file(sec_path, "db_password", ""),
        imap_password=_read_secret_file(sec_path, "imap_password", ""),
        dadata_api_key=_read_secret_file(sec_path, "dadata_api_key", ""),
        dadata_secret_key=_read_secret_file(sec_path, "dadata_secret_key", ""),
        onec_api_key=_read_secret_file(sec_path, "onec_api_key", ""),
        ui_secret_key=_read_secret_file(sec_path, "ui_secret_key", "dev-fallback-secret"),
        ui_admin_password=_read_secret_file(sec_path, "ui_admin_password", "admin123"),
    )

    if os.environ.get("TEST_DATABASE_URL"):
        cfg.database_url_override = os.environ["TEST_DATABASE_URL"]

    return cfg


@lru_cache(maxsize=1)
def get_config() -> BootstrapConfig:
    return load_bootstrap_config()
