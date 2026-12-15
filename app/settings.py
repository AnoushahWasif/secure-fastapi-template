from functools import lru_cache
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, HttpUrl, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# What scripts/dev_idp.py serves. Plain http, so only a local run can trust it (THREAT_MODEL S4).
DEV_ISSUER = "http://localhost:9000"


class Settings(BaseSettings):
    """Read from the environment, prefix APP_.

    There's deliberately no setting that turns a security control off (ARCHITECTURE decision 10).
    """

    model_config = SettingsConfigDict(env_prefix="APP_", extra="forbid", frozen=True)

    environment: Literal["local", "test", "production"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    table_name: str = Field(default="notes", min_length=3, max_length=255, pattern=r"^[A-Za-z0-9_.-]+$")
    # Only for DynamoDB Local. Unset, boto3 uses the real service for the region it runs in.
    dynamodb_endpoint_url: HttpUrl | None = None
    # Plain strings, not HttpUrl: the issuer is compared character for character with the token's `iss`,
    # and HttpUrl would add a trailing slash.
    oidc_issuer: str = Field(default=DEV_ISSUER, max_length=512)
    oidc_audience: str = Field(default="notes-api", min_length=1, max_length=255)
    # Which claim must equal oidc_audience. Most providers put it in `aud`. Cognito access tokens have no `aud`:
    # set `client_id` and the app client's id as the audience.
    oidc_audience_claim: Literal["aud", "client_id"] = "aud"
    oidc_jwks_url: str = Field(default=f"{DEV_ISSUER}/.well-known/jwks.json", max_length=512)

    @model_validator(mode="after")
    def _identity_provider_over_https(self) -> Self:
        schemes = {"https", "http"} if self.environment == "local" else {"https"}
        for name in ("oidc_issuer", "oidc_jwks_url"):
            url = urlsplit(getattr(self, name))
            if url.scheme not in schemes or not url.hostname:
                raise ValueError(f"{name} must be an {' or '.join(sorted(schemes))} URL in {self.environment}")
        return self

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
