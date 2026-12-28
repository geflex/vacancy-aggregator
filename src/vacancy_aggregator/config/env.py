"""Secrets and environment-specific settings from `.env` / environment (spec §9)."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class EnvSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        # Field names work in the constructor too: with `extra="ignore"` a keyword matching only
        # the field (not its `VA_*` alias) was silently dropped, and tests wrote to the real
        # `data/` instead of `tmp_path`.
        validate_by_name=True,
    )

    database_url: str = "postgresql+asyncpg://va:va@localhost:5434/va"
    config_path: Path = Field(Path("config/settings.yaml"), validation_alias="VA_CONFIG_PATH")
    data_dir: Path = Field(Path("data"), validation_alias="VA_DATA_DIR")
    save_failures: bool = Field(True, validation_alias="VA_SAVE_FAILURES")
    # A backup before every migration (spec 019 §3); off in tests and on branch stands.
    db_backup: bool = Field(True, validation_alias="VA_DB_BACKUP")
    # The skills registry (spec 007 §2); default: skills.yaml next to settings.yaml.
    skills_path_override: Path | None = Field(None, validation_alias="VA_SKILLS_PATH")
    # The specializations registry (spec 013 §2); default: next to settings.yaml.
    specializations_path_override: Path | None = Field(
        None, validation_alias="VA_SPECIALIZATIONS_PATH"
    )
    # The places registry (spec 022 §2); default: places.yaml next to settings.yaml.
    places_path_override: Path | None = Field(None, validation_alias="VA_PLACES_PATH")
    # LLM providers, commands and defaults (spec 055); default: llm.yaml next to settings.yaml.
    llm_path_override: Path | None = Field(None, validation_alias="VA_LLM_PATH")
    # The prompt library (spec 050 §3.1); default: prompts.yaml next to settings.yaml.
    prompts_path_override: Path | None = Field(None, validation_alias="VA_PROMPTS_PATH")

    # Log files in `data/logs` (spec 044): the level is read by `config.logs.setup_logging`,
    # the directory can be moved for tests and unusual deployments.
    log_level: str = Field("INFO", validation_alias="VA_LOG_LEVEL")
    log_dir_override: Path | None = Field(None, validation_alias="VA_LOG_DIR")

    # The analyst's database role password (spec 025 §5 p.1); unset: the analyst is off.
    analyst_db_password: SecretStr | None = Field(None, validation_alias="VA_ANALYST_DB_PASSWORD")

    telegram_api_id: int | None = None
    telegram_api_hash: SecretStr | None = None
    telegram_bot_token: SecretStr | None = None

    # Optional: hh.ru is geo-blocked outside Russia; without it requests go direct (system VPN).
    hh_proxy_url: str | None = None

    @property
    def skills_path(self) -> Path:
        return self.skills_path_override or self.config_path.parent / "skills.yaml"

    @property
    def llm_path(self) -> Path:
        return self.llm_path_override or self.config_path.parent / "llm.yaml"

    @property
    def prompts_path(self) -> Path:
        return self.prompts_path_override or self.config_path.parent / "prompts.yaml"

    @property
    def secrets_path(self) -> Path:
        """API keys entered in the UI (spec 015 §3), next to the other local data."""
        return self.data_dir / "secrets.yaml"

    @property
    def logs_dir(self) -> Path:
        """Rotated log files of api, worker and CLI runs (spec 044)."""
        return self.log_dir_override or self.data_dir / "logs"

    @property
    def specializations_path(self) -> Path:
        return (
            self.specializations_path_override or self.config_path.parent / "specializations.yaml"
        )

    @property
    def places_path(self) -> Path:
        return self.places_path_override or self.config_path.parent / "places.yaml"


@lru_cache
def get_env() -> EnvSettings:
    return EnvSettings()
