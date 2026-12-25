"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for PaisaWapas backend."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    sarvam_api_key: str = ""
    allowed_origins: str = "http://localhost:3000"
    database_path: str = "backend/data/paisa_wapas.db"
    session_ttl_hours: int = 24
    max_upload_bytes: int = 10_485_760
    max_audio_bytes: int = 5_242_880
    max_pdf_pages: int = 10
    rate_limit_per_minute: int = 20
    prism_high_threshold: float = 0.90
    prism_mid_threshold: float = 0.50
    rule_bundle_version: str = "v1.0.0"
    pricing_table_version: str = "2026-12-v1"

    def get_allowed_origins_list(self) -> list[str]:
        """Return explicit non-empty CORS origin list."""
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    def has_sarvam_api_key(self) -> bool:
        """Check whether a non-placeholder Sarvam API key is configured."""
        key = self.sarvam_api_key.strip()
        return bool(key and key != "your_sarvam_api_key_here")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
