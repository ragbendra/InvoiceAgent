"""Application configuration loaded from environment variables."""

import re

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for local development and Docker."""

    database_url: str = "postgresql+psycopg://invoice:invoice@postgres:5432/invoices"
    redis_url: str = "redis://redis:6379/0"
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-2.5-flash"
    verify_infra_on_startup: bool = False
    n8n_callback_url: str | None = None
    demo_password: str | None = None

    @field_validator("database_url")
    @classmethod
    def use_psycopg_driver(cls, url: str) -> str:
        """Accept a plain postgres:// URL, as Neon and Render provide it."""

        return re.sub(r"^postgres(ql)?://", "postgresql+psycopg://", url)

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
