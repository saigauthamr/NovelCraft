"""App-local settings, .env loading, and masked secret resolution.

Secrets never live inside a Project's Git-tracked folder; they are resolved from
environment variables or stored strictly inside app-local data_dir (~/.novelcraft).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


def mask_secret(value: str | None) -> str | None:
    """Return a masked representation safe for API responses and logs."""
    if not value:
        return None
    if value.startswith("env:"):
        return value
    if len(value) <= 8:
        return "****"
    return f"{value[:4]}...{value[-4:]}"


def resolve_secret(ref: str | None, env: dict[str, str] | None = None) -> str | None:
    """Resolve either an ``env:VAR_NAME`` reference or a raw app-local secret string."""
    if not ref:
        return None
    if ref.startswith("env:"):
        var_name = ref[4:].strip()
        source = env if env is not None else os.environ
        val = source.get(var_name)
        return val if val else None
    return ref


class SecretRef(BaseModel):
    """Serializable reference to an API key or credential."""

    raw_ref: str | None = None

    def resolve(self, env: dict[str, str] | None = None) -> str | None:
        return resolve_secret(self.raw_ref, env=env)

    def masked(self) -> str | None:
        return mask_secret(self.raw_ref)


class LangfuseConfig(BaseModel):
    """Optional Langfuse v3 observability configuration."""

    enabled: bool = False
    public_key: str | None = None
    secret_key_ref: str | None = None
    base_url: str | None = None

    def is_configured(self, env: dict[str, str] | None = None) -> bool:
        return bool(
            self.enabled
            and self.public_key
            and resolve_secret(self.secret_key_ref, env=env)
            and self.base_url
        )

    def to_safe_dict(self) -> dict[str, object]:
        return {
            "enabled": self.enabled,
            "public_key": mask_secret(self.public_key),
            "secret_key_masked": mask_secret(self.secret_key_ref),
            "base_url": self.base_url,
            "configured": self.is_configured(),
        }


class AppSettings(BaseSettings):
    """Top-level NovelCraft application settings loaded from env and .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    host: str = Field(default="127.0.0.1", alias="NOVELCRAFT_HOST")
    port: int = Field(default=8000, alias="NOVELCRAFT_PORT")
    in_docker: bool = Field(default=False, alias="NOVELCRAFT_IN_DOCKER")
    data_dir: Path = Field(
        default_factory=lambda: Path.home() / ".novelcraft",
        alias="NOVELCRAFT_DATA_DIR",
    )
    projects_dir: Path = Field(
        default_factory=lambda: Path("./projects"),
        alias="NOVELCRAFT_PROJECTS_DIR",
    )
    cors_origins: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173",
        alias="NOVELCRAFT_CORS_ORIGINS",
    )

    # Neo4j / DozerDB
    neo4j_uri: str = Field(default="bolt://localhost:7687", alias="NEO4J_URI")
    neo4j_user: str = Field(default="neo4j", alias="NEO4J_USER")
    neo4j_password: SecretStr = Field(
        default=SecretStr("novelcraft_dev_password"),
        alias="NEO4J_PASSWORD",
    )
    neo4j_isolation_mode: Literal["auto", "database", "property"] = Field(
        default="auto",
        alias="NEO4J_ISOLATION_MODE",
    )

    # Local provider default URLs
    ollama_base_url: str = Field(default="http://localhost:11434", alias="OLLAMA_BASE_URL")
    lmstudio_base_url: str = Field(default="http://localhost:1234/v1", alias="LMSTUDIO_BASE_URL")

    # Optional Langfuse v3 observability
    langfuse_public_key: str | None = Field(default=None, alias="LANGFUSE_PUBLIC_KEY")
    langfuse_secret_key: SecretStr | None = Field(default=None, alias="LANGFUSE_SECRET_KEY")
    langfuse_base_url: str | None = Field(default=None, alias="LANGFUSE_BASE_URL")

    @property
    def resolved_data_dir(self) -> Path:
        return self.data_dir.expanduser().resolve()

    @property
    def resolved_projects_dir(self) -> Path:
        return self.projects_dir.expanduser().resolve()

    @property
    def sqlite_db_path(self) -> Path:
        return self.resolved_data_dir / "novelcraft.db"

    @property
    def checkpoints_db_path(self) -> Path:
        return self.resolved_data_dir / "checkpoints.db"

    def ensure_dirs(self) -> None:
        self.resolved_data_dir.mkdir(parents=True, exist_ok=True)
        self.resolved_projects_dir.mkdir(parents=True, exist_ok=True)

    def default_ollama_url(self) -> str:
        if self.in_docker and self.ollama_base_url == "http://localhost:11434":
            return "http://host.docker.internal:11434"
        return self.ollama_base_url

    def default_lmstudio_url(self) -> str:
        if self.in_docker and self.lmstudio_base_url == "http://localhost:1234/v1":
            return "http://host.docker.internal:1234/v1"
        return self.lmstudio_base_url

    def langfuse_from_env(self) -> LangfuseConfig:
        has_all = bool(
            self.langfuse_public_key
            and self.langfuse_secret_key
            and self.langfuse_secret_key.get_secret_value()
            and self.langfuse_base_url
        )
        return LangfuseConfig(
            enabled=has_all,
            public_key=self.langfuse_public_key,
            secret_key_ref="env:LANGFUSE_SECRET_KEY" if self.langfuse_secret_key else None,
            base_url=self.langfuse_base_url,
        )

    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]
