"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def normalize_database_url(url: str) -> str:
    """Normalize Render-style postgres:// URLs to SQLAlchemy 2.x postgresql://."""
    cleaned = url.strip()
    if cleaned.startswith("postgres://"):
        return "postgresql://" + cleaned[len("postgres://") :]
    return cleaned


class Settings(BaseSettings):
    """Centralized settings for MEDGUARD backend."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="MEDGUARD_",
        extra="ignore",
    )

    env: str = Field(default="development")
    app_name: str = Field(default="MEDGUARD")
    debug: bool = Field(default=False)

    database_url: str = Field(default="sqlite:///./medguard_dev.db")

    secret_key: str = Field(default="dev-only-insecure-change-in-production-medguard-2026")
    jwt_algorithm: str = Field(default="HS256")
    access_token_expire_minutes: int = Field(default=480)
    otp_expire_minutes: int = Field(default=1440, ge=1)

    cors_origins: str = Field(default="http://localhost:5173,http://127.0.0.1:5173")
    cors_origin_regex: str | None = Field(default=None)

    # Inventory Truth Engine parameters
    stale_inventory_days: int = Field(default=30, ge=1)
    unusual_jump_multiplier: float = Field(default=3.0, ge=1.1)
    unusual_jump_min_delta: int = Field(default=100, ge=1)

    # Rate limits
    auth_rate_limit_per_min: int = Field(default=30, ge=1)
    api_rate_limit_per_min: int = Field(default=300, ge=1)
    rate_limit_enabled: bool = Field(default=True)

    @field_validator("database_url", mode="before")
    @classmethod
    def _normalize_db_url(cls, value: str) -> str:
        return normalize_database_url(str(value))

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip().rstrip("/") for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    return Settings()
