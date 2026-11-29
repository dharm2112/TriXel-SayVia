from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_HOSPITAL_ID = UUID("11111111-1111-4111-8111-111111111111")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str
    database_url_unpooled: str | None = None

    @field_validator("database_url", "database_url_unpooled", mode="before")
    @classmethod
    def normalize_postgres_url(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        cleaned = value.strip()
        if cleaned.startswith("postgres://"):
            return "postgresql+psycopg://" + cleaned[len("postgres://") :]
        if cleaned.startswith("postgresql://"):
            return "postgresql+psycopg://" + cleaned[len("postgresql://") :]
        return cleaned
    hospital_id: UUID = DEFAULT_HOSPITAL_ID
    app_environment: Literal["development", "test", "production"] = Field(
        default="production",
        validation_alias=AliasChoices("APP_ENV", "APP_ENVIRONMENT", "app_environment"),
    )
    auth_mode: Literal["oidc", "development"] = "oidc"
    oidc_issuer: str | None = None
    oidc_discovery_url: str | None = None
    oidc_client_id: str | None = None
    oidc_client_secret: str | None = None
    oidc_redirect_uri: str | None = None
    session_secret: str | None = None
    session_cookie_secure: bool = True
    session_ttl_minutes: int = Field(default=480, gt=0, le=1440)
    frontend_origin: str = "http://localhost:3000"
    staff_frontend_url: str = "http://localhost:3000/staff"
    speech_provider: Literal["azure", "sarvam"] = "azure"
    azure_speech_key: SecretStr | None = None
    azure_speech_endpoint: str | None = None
    sarvam_api_key: SecretStr | None = None
    sarvam_base_url: str = "https://api.sarvam.ai"
    sarvam_stt_model: str = "saaras:v4"
    sarvam_tts_model: str = "bulbul:v4-flash"
    sarvam_tts_speaker: str = "kavya_hi_conversational"
    sarvam_tts_output_codec: Literal["wav", "mp3"] = "wav"
    llm_provider: Literal["deterministic", "ollama", "groq", "gemini"] = "deterministic"
    llm_fallback_provider: Literal["none", "deterministic", "ollama", "groq", "gemini"] = "deterministic"
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen3:4b"
    groq_api_key: SecretStr | None = None
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_model: str = "qwen/qwen3.8-27b"
    google_api_key: SecretStr | None = None
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    gemini_model: str = "gemini-2.5-flash"
    llm_timeout_seconds: float = Field(default=10.0, gt=0, le=60)

    @model_validator(mode="after")
    def validate_auth_configuration(self) -> "Settings":
        if self.auth_mode == "development" and self.app_environment != "development":
            raise ValueError("Development authentication is only allowed in development.")
        if self.app_environment == "production" and self.auth_mode != "oidc":
            raise ValueError("Production requires OIDC authentication.")
        if self.session_secret is None or len(self.session_secret) < 32:
            raise ValueError("SESSION_SECRET must contain at least 32 characters.")
        if self.auth_mode == "oidc" and not all(
            (
                self.oidc_issuer,
                self.oidc_discovery_url,
                self.oidc_client_id,
                self.oidc_client_secret,
                self.oidc_redirect_uri,
            )
        ):
            raise ValueError("OIDC mode requires issuer, discovery, client, and redirect settings.")
        if self.app_environment == "production" and not self.session_cookie_secure:
            raise ValueError("Production requires secure session cookies.")
        if self.app_environment == "production" and not self.frontend_origin.startswith("https://"):
            raise ValueError("Production frontend origin must use HTTPS.")
        if self.app_environment == "production" and (
            not self.oidc_issuer.startswith("https://")
            or not self.oidc_discovery_url.startswith("https://")
            or not self.oidc_redirect_uri.startswith("https://")
            or not self.staff_frontend_url.startswith("https://")
        ):
            raise ValueError("Production OIDC and staff frontend URLs must use HTTPS.")
        has_speech_key = bool(
            self.azure_speech_key and self.azure_speech_key.get_secret_value().strip()
        )
        has_speech_endpoint = bool(
            self.azure_speech_endpoint and self.azure_speech_endpoint.strip()
        )
        if has_speech_key != has_speech_endpoint:
            raise ValueError("Configure both AZURE_SPEECH_KEY and AZURE_SPEECH_ENDPOINT.")
        if has_speech_endpoint:
            endpoint = urlsplit(self.azure_speech_endpoint)
            if (
                endpoint.scheme != "https"
                or not endpoint.hostname
                or not endpoint.hostname.endswith(".cognitiveservices.azure.com")
                or endpoint.username is not None
                or endpoint.password is not None
                or endpoint.path not in {"", "/"}
                or endpoint.query
                or endpoint.fragment
            ):
                raise ValueError(
                    "AZURE_SPEECH_ENDPOINT must be an HTTPS Azure Cognitive Services resource endpoint."
                )
        sarvam_url = urlsplit(self.sarvam_base_url)
        if (
            sarvam_url.scheme != "https"
            or not sarvam_url.hostname
            or sarvam_url.username is not None
            or sarvam_url.password is not None
            or sarvam_url.query
            or sarvam_url.fragment
        ):
            raise ValueError("SARVAM_BASE_URL must be an HTTPS URL without credentials or query parameters.")
        for field_name, raw_url in (
            ("GROQ_BASE_URL", self.groq_base_url),
            ("GEMINI_BASE_URL", self.gemini_base_url),
        ):
            parsed_url = urlsplit(raw_url)
            if (
                parsed_url.scheme != "https"
                or not parsed_url.hostname
                or parsed_url.username is not None
                or parsed_url.password is not None
                or parsed_url.query
                or parsed_url.fragment
            ):
                raise ValueError(
                    f"{field_name} must be an HTTPS URL without credentials or query parameters."
                )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
