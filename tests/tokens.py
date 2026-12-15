"""The test identity provider: its URLs here, its keys and token minting alongside the auth code."""

from typing import Literal

from app.settings import Settings

ISSUER = "https://issuer.test/pool-1"
AUDIENCE = "notes-api"
JWKS_URL = f"{ISSUER}/.well-known/jwks.json"


def settings_for(environment: Literal["local", "test", "production"] = "test") -> Settings:
    return Settings(environment=environment, oidc_issuer=ISSUER, oidc_audience=AUDIENCE, oidc_jwks_url=JWKS_URL)
