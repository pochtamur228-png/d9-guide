"""Настройки из переменных окружения. Секреты в коде не хранятся."""
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FINTRACK_", env_file=".env", extra="ignore")

    env: str = Field(default="production", pattern="^(production|development|test)$")
    database_url: str = "postgresql+psycopg://fintrack:fintrack@localhost:5432/fintrack"

    bot_token: str = Field(min_length=10)
    owner_telegram_id: int = Field(gt=0)
    initdata_max_age: int = Field(default=86400, gt=0)

    webhook_path_secret: str = ""
    webhook_header_secret: str = ""

    base_currency: str = "KZT"
    timezone: str = "Asia/Almaty"

    rate_limit_per_minute: int = 120
    max_upload_bytes: int = 5 * 1024 * 1024

    @property
    def is_production(self) -> bool:
        return self.env == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
