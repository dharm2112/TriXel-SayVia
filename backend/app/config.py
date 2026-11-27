from functools import lru_cache
from typing import Literal
from uuid import UUID

from pydantic import AliasChoices, Field, model_validator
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
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
