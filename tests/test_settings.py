import pytest
from pydantic import ValidationError

from app.settings import DEV_ISSUER, Settings

HTTPS_ISSUER = "https://issuer.example.com/pool-1"
HTTPS_JWKS = f"{HTTPS_ISSUER}/.well-known/jwks.json"


def test_a_local_run_trusts_the_dev_identity_provider_by_default() -> None:
    settings = Settings(environment="local")

    assert settings.oidc_issuer == DEV_ISSUER
    assert settings.oidc_jwks_url.startswith(DEV_ISSUER)


@pytest.mark.parametrize("environment", ["test", "production"])
def test_outside_local_runs_the_dev_identity_provider_is_refused(environment: str) -> None:
    with pytest.raises(ValidationError, match="oidc_issuer must be an https URL"):
        Settings(environment=environment)


def test_production_refuses_keys_fetched_over_http() -> None:
    with pytest.raises(ValidationError, match="oidc_jwks_url"):
        Settings(environment="production", oidc_issuer=HTTPS_ISSUER, oidc_jwks_url="http://issuer.example.com/jwks")


@pytest.mark.parametrize(
    "url", ["file:///etc/passwd", "ftp://issuer.example.com/jwks", "https://", "issuer.example.com"]
)
def test_a_url_that_isnt_http_with_a_host_is_refused_even_locally(url: str) -> None:
    with pytest.raises(ValidationError, match="oidc_jwks_url"):
        Settings(environment="local", oidc_jwks_url=url)


def test_the_issuer_is_kept_exactly_as_written() -> None:
    settings = Settings(environment="production", oidc_issuer=HTTPS_ISSUER, oidc_jwks_url=HTTPS_JWKS)

    assert settings.oidc_issuer == HTTPS_ISSUER


def test_the_identity_provider_comes_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENVIRONMENT", "production")
    monkeypatch.setenv("APP_OIDC_ISSUER", HTTPS_ISSUER)
    monkeypatch.setenv("APP_OIDC_JWKS_URL", HTTPS_JWKS)
    monkeypatch.setenv("APP_OIDC_AUDIENCE", "my-api")

    settings = Settings()

    assert (settings.oidc_issuer, settings.oidc_audience) == (HTTPS_ISSUER, "my-api")


def test_the_audience_claim_is_aud_or_client_id_and_nothing_else(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Settings().oidc_audience_claim == "aud"
    monkeypatch.setenv("APP_OIDC_AUDIENCE_CLAIM", "client_id")
    assert Settings().oidc_audience_claim == "client_id"
    monkeypatch.setenv("APP_OIDC_AUDIENCE_CLAIM", "azp")
    with pytest.raises(ValidationError, match="oidc_audience_claim"):
        Settings()
