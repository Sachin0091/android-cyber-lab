"""Application configuration loaded exclusively from environment variables."""
from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

INSECURE_DEFAULT_SECRET = "change-me-development-only-secret-key-000000"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    app_name: str = "Android Security Lab"
    app_version: str = "1.0.0"
    app_env: Literal["development", "production", "test"] = "development"
    log_level: str = "INFO"

    # Security
    secret_key: str = INSECURE_DEFAULT_SECRET
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = Field(default=30, ge=1, le=720)
    device_token_minutes: int = Field(default=15, ge=1, le=120)
    ws_ticket_seconds: int = Field(default=60, ge=5, le=600)
    admin_username: str = "admin"
    admin_password: str = ""
    cors_origins: str = "http://localhost:5173,https://localhost:8443"
    trust_proxy_headers: bool = True

    # Persistence
    database_url: str = "postgresql+asyncpg://cyberlab:cyberlab@localhost:5432/cyberlab"
    redis_url: str = "redis://localhost:6379/0"
    redis_pubsub: bool = True
    auto_create_schema: bool = False

    # Rate limits (requests per window)
    rate_limit_default_per_minute: int = 240
    rate_limit_login_per_minute: int = 10
    rate_limit_register_per_minute: int = 10

    # Media
    media_dir: str = "/data/media"
    max_upload_mb: int = Field(default=50, ge=1, le=1024)

    # Sessions
    session_max_minutes: int = Field(default=30, ge=1, le=240)
    session_consent_seconds: int = Field(default=90, ge=10, le=600)
    device_offline_seconds: int = Field(default=90, ge=15, le=3600)

    # WebRTC / TURN
    stun_urls: str = "stun:stun.l.google.com:19302"
    turn_urls: str = ""
    turn_secret: str = ""
    turn_ttl_seconds: int = Field(default=3600, ge=60, le=86400)

    public_base_url: str = "https://localhost:8443"

    @field_validator("log_level")
    @classmethod
    def _upper(cls, v: str) -> str:
        return v.upper()

    @model_validator(mode="after")
    def _production_guards(self) -> "Settings":
        if self.app_env == "production":
            if self.secret_key == INSECURE_DEFAULT_SECRET or len(self.secret_key) < 32:
                raise ValueError("SECRET_KEY must be set to a random value of >= 32 characters in production")
            if len(self.admin_password) < 12:
                raise ValueError("ADMIN_PASSWORD must be at least 12 characters in production")
            if self.turn_urls and len(self.turn_secret) < 16:
                raise ValueError("TURN_SECRET must be >= 16 characters when TURN_URLS is set")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def stun_url_list(self) -> list[str]:
        return [u.strip() for u in self.stun_urls.split(",") if u.strip()]

    @property
    def turn_url_list(self) -> list[str]:
        return [u.strip() for u in self.turn_urls.split(",") if u.strip()]

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()
