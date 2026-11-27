from functools import lru_cache
from uuid import UUID

from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_HOSPITAL_ID = UUID("11111111-1111-4111-8111-111111111111")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str
    hospital_id: UUID = DEFAULT_HOSPITAL_ID


@lru_cache
def get_settings() -> Settings:
    return Settings()
