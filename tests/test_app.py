import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.settings import Settings
from tests.conftest import build_app
from tests.tokens import ISSUER, JWKS_URL, settings_for


def test_health_says_ok_and_nothing_more(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_there_are_no_docs_pages(client: TestClient) -> None:
    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404


def test_the_openapi_document_is_served_outside_production_only() -> None:
    with TestClient(build_app(settings_for("local"))) as local:
        assert local.get("/openapi.json").status_code == 200
    with TestClient(build_app(settings_for("production"))) as production:
        assert production.get("/openapi.json").status_code == 404


def test_settings_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENVIRONMENT", "production")
    monkeypatch.setenv("APP_LOG_LEVEL", "WARNING")
    monkeypatch.setenv("APP_OIDC_ISSUER", ISSUER)
    monkeypatch.setenv("APP_OIDC_JWKS_URL", JWKS_URL)

    settings = Settings()

    assert settings.is_production
    assert settings.log_level == "WARNING"


def test_an_unknown_environment_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENVIRONMENT", "prod")

    with pytest.raises(ValidationError):
        Settings()
