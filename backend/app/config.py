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
    session_secret: str | None = None
    session_cookie_secure: bool = True
    session_ttl_minutes: int = Field(default=480, gt=0, le=1440)
    login_rate_limit_max_attempts: int = Field(default=5, gt=0, le=100)
    login_rate_limit_window_seconds: int = Field(default=300, gt=0, le=3600)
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
    llm_max_retries: int = Field(default=1, ge=0, le=3)

    # RAG & Relevance settings
    rag_min_relevance_score: float = Field(default=0.25, ge=0.0, le=5.0)
    rag_max_chunks: int = Field(default=5, ge=1, le=20)

    # Audio preprocessing & noise reduction settings
    audio_preprocessing_enabled: bool = True
    audio_noise_reduction_enabled: bool = True
    audio_noise_reduction_prop_decrease: float = Field(default=0.75, ge=0.0, le=1.0)
    audio_highpass_cutoff_hz: int = Field(default=80, ge=20, le=300)
    audio_vad_enabled: bool = True
    audio_vad_silence_threshold_db: float = Field(default=-45.0, ge=-80.0, le=-10.0)
    audio_vad_min_speech_ms: int = Field(default=120, ge=20, le=2000)
    audio_target_peak_dbfs: float = Field(default=-3.0, ge=-12.0, le=-0.5)

    # Phase 2: Queue, Tracking & Email Notification settings
    email_provider: Literal["local", "resend"] = "local"
    resend_api_key: SecretStr | None = None
    resend_base_url: str = "https://api.resend.com"
    email_from_address: str = "SayVia Hospital <noreply@sayvia.local>"
    tracking_base_url: str = "http://localhost:3000/track"
    queue_default_consult_minutes: int = Field(default=10, ge=2, le=120)
    queue_checkin_window_minutes: int = Field(default=120, ge=15, le=720)
    queue_checkin_late_grace_minutes: int = Field(default=30, ge=0, le=240)
    near_turn_threshold: int = Field(default=2, ge=0, le=10)
    email_webhook_secret: SecretStr | None = None

    # Phase 4: Clinical Dictation & Digital Prescription settings
    clinical_ai_enabled: bool = True
    clinical_ai_provider: Literal["deterministic", "gemini", "groq"] = "deterministic"
    clinical_ai_model: str = ""
    clinical_ai_timeout_seconds: int = Field(default=15, ge=3, le=60)
    clinical_ai_max_retries: int = Field(default=1, ge=0, le=3)
    clinical_max_audio_bytes: int = Field(default=10 * 1024 * 1024, ge=1024, le=25 * 1024 * 1024)
    clinical_max_audio_seconds: int = Field(default=180, ge=10, le=600)
    prescription_issuance_enabled: bool = True
    prescription_production_issuance_enabled: bool = False
    pharmacy_dispensing_enabled: bool = True
    pharmacy_production_dispensing_enabled: bool = False

    # Phase 6: Inventory, Batch, Expiry & Procurement settings
    inventory_enabled_by_default: bool = False
    inventory_default_reservation_ttl_minutes: int = Field(default=120, ge=5, le=1440)
    inventory_min_shelf_life_days: int = Field(default=7, ge=0, le=365)

    # Phase 7.5: Payment Gateway & Environment Separation
    payment_provider: Literal["disabled", "fake_local", "razorpay"] = "disabled"
    payment_mode: Literal["test", "live"] = "test"
    razorpay_key_id: str | None = None
    razorpay_key_secret: SecretStr | None = None
    razorpay_webhook_secret: SecretStr | None = None
    razorpay_base_url: str = "https://api.razorpay.com/v1"
    payment_order_ttl_minutes: int = Field(default=30, ge=5, le=120)
    payment_timeout_seconds: float = Field(default=15.0, gt=1.0, le=60.0)

    @model_validator(mode="after")
    def validate_auth_configuration(self) -> "Settings":
        if self.session_secret is None or len(self.session_secret) < 32:
            raise ValueError("SESSION_SECRET must contain at least 32 characters.")
        if self.app_environment == "production" and not self.session_cookie_secure:
            raise ValueError("Production requires secure session cookies.")
        if self.app_environment == "production" and not self.frontend_origin.startswith("https://"):
            raise ValueError("Production frontend origin must use HTTPS.")
        if self.app_environment == "production" and not self.staff_frontend_url.startswith("https://"):
            raise ValueError("Production staff frontend URL must use HTTPS.")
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
            ("RAZORPAY_BASE_URL", self.razorpay_base_url),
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

        if self.app_environment == "production" and self.payment_provider == "fake_local":
            raise ValueError("Production cannot use PAYMENT_PROVIDER=fake_local.")
        if self.app_environment == "production" and self.payment_provider == "razorpay" and self.payment_mode == "live":
            key_id = (self.razorpay_key_id or "").strip()
            key_sec = self.razorpay_key_secret.get_secret_value().strip() if self.razorpay_key_secret else ""
            wh_sec = self.razorpay_webhook_secret.get_secret_value().strip() if self.razorpay_webhook_secret else ""
            if not key_id or not key_sec or not wh_sec:
                raise ValueError("Live Razorpay mode in production requires RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET, and RAZORPAY_WEBHOOK_SECRET.")
            if not key_id.startswith("rzp_live_"):
                raise ValueError("Live Razorpay mode requires an rzp_live_ key_id.")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
