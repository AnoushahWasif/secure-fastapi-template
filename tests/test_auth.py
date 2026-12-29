import logging
import time
import urllib.error
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.auth import MAX_TOKEN_BYTES, KeySet, TokenVerifier
from app.logs import JsonFormatter
from tests.conftest import build_app
from tests.tokens import AUDIENCE, ISSUER, JWKS_URL, OTHER_KEY, hs256_with_public_key, jwks, mint, unsigned

NOW = int(time.time())


def _whoami(client: TestClient, token: str) -> Any:
    return client.get("/_test/whoami", headers={"Authorization": f"Bearer {token}"})


def test_a_valid_token_gets_through_as_its_subject(client: TestClient) -> None:
    response = _whoami(client, mint())

    assert response.status_code == 200
    assert response.json() == {"subject": "alice-sub"}


@pytest.mark.parametrize("header", [None, "", "Bearer", "Bearer ", "Basic YWxpY2U6cGFzc3dvcmQ=", "Token abc"])
def test_no_bearer_token_means_sign_in_required(client: TestClient, header: str | None) -> None:
    headers = {} if header is None else {"Authorization": header}

    response = client.get("/_test/whoami", headers=headers)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["title"] == "Sign-in required"


BAD_TOKENS = {
    "garbage": "not-a-token",
    "three-garbage-parts": "a.b.c",
    "signed-by-another-key": mint(key=OTHER_KEY),
    "unknown-kid": mint(kid="someone-elses-key"),
    "no-kid": mint(kid=None),
    "alg-none": unsigned(),
    "hs256-keyed-with-our-public-key": hs256_with_public_key(),
    "expired": mint(exp=NOW - 60),
    "not-yet-valid": mint(nbf=NOW + 120),
    "no-expiry": mint(exp=None),
    "wrong-issuer": mint(iss="https://evil.example.com"),
    "issuer-with-trailing-slash": mint(iss=f"{ISSUER}/"),
    "no-issuer": mint(iss=None),
    "wrong-audience": mint(aud="another-api"),
    "no-audience": mint(aud=None),
    "no-subject": mint(sub=None),
    "empty-subject": mint(sub=""),
    "oversized-subject": mint(sub="x" * 256),
    "subject-not-a-string": mint(sub=42),
    "scope-not-a-string": mint(scope=["test/read"]),
}


@pytest.mark.parametrize("token", BAD_TOKENS.values(), ids=BAD_TOKENS.keys())
def test_a_token_we_shouldnt_trust_is_refused(client: TestClient, token: str) -> None:
    response = _whoami(client, token)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == 'Bearer error="invalid_token"'
    assert response.json()["title"] == "The token isn't valid"


def test_a_token_over_the_size_limit_is_refused_without_parsing(client: TestClient) -> None:
    assert _whoami(client, "a" * (MAX_TOKEN_BYTES + 1)).status_code == 401


def test_a_few_seconds_of_clock_skew_are_allowed(client: TestClient) -> None:
    assert _whoami(client, mint(exp=NOW - 10, nbf=NOW + 10)).status_code == 200


def test_an_audience_list_including_ours_is_accepted(client: TestClient) -> None:
    assert _whoami(client, mint(aud=["another-api", AUDIENCE])).status_code == 200


def test_a_valid_token_without_the_scope_is_forbidden(client: TestClient) -> None:
    response = _whoami(client, mint(scope="notes/read"))

    assert response.status_code == 403
    assert response.headers["www-authenticate"] == 'Bearer error="insufficient_scope", scope="test/read"'
    assert response.json()["title"] == "The token doesn't allow this"


@pytest.mark.parametrize("scope", [None, "", "test/readx", "TEST:READ", "test/read-only"])
def test_scopes_match_exactly(client: TestClient, scope: str | None) -> None:
    assert _whoami(client, mint(scope=scope)).status_code == 403


def test_with_the_issuer_unreachable_sign_in_is_unavailable_not_bypassed() -> None:
    def down(_url: str) -> dict[str, Any]:
        raise urllib.error.URLError("connection refused")

    app = build_app(token_verifier=TokenVerifier(ISSUER, AUDIENCE, KeySet(JWKS_URL, fetch=down)))
    with TestClient(app) as client:
        response = _whoami(client, mint())

    assert response.status_code == 503
    assert response.json()["title"] == "Sign-in isn't available right now"


def test_the_reason_a_token_failed_is_logged_but_never_the_token(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    token = mint(exp=NOW - 60)
    with caplog.at_level(logging.INFO, logger="app.auth"):
        _whoami(client, token)

    written = "\n".join(JsonFormatter().format(r) for r in caplog.records)
    assert "Token refused: ExpiredSignatureError" in written
    assert token not in written
    assert token.split(".")[2] not in written


def _cognito_client() -> TestClient:
    keys = KeySet(JWKS_URL, fetch=lambda _url: jwks())
    return TestClient(build_app(token_verifier=TokenVerifier(ISSUER, AUDIENCE, keys, audience_claim="client_id")))


def _cognito(**overrides: Any) -> str:
    """What a Cognito access token carries: no `aud`, the app client in `client_id`, and token_use=access."""
    defaults: dict[str, Any] = {"aud": None, "client_id": AUDIENCE, "token_use": "access"}
    return mint(**(defaults | overrides))


def test_in_client_id_mode_a_cognito_access_token_gets_through() -> None:
    with _cognito_client() as client:
        assert _whoami(client, _cognito()).status_code == 200


COGNITO_BAD_TOKENS = {
    "id-token": mint(token_use="id"),
    "id-token-with-client-id": _cognito(token_use="id"),
    "no-token-use": _cognito(token_use=None),
    "another-app-client": _cognito(client_id="someone-elses-client"),
    "aud-but-no-client-id": mint(),
    "client-id-not-a-string": _cognito(client_id=["notes-api"]),
}


@pytest.mark.parametrize("token", COGNITO_BAD_TOKENS.values(), ids=COGNITO_BAD_TOKENS.keys())
def test_in_client_id_mode_anything_but_our_clients_access_token_is_refused(token: str) -> None:
    with _cognito_client() as client:
        assert _whoami(client, token).status_code == 401


def test_in_aud_mode_a_cognito_access_token_is_refused(client: TestClient) -> None:
    # The default: a token with no `aud` doesn't get in just because it names us in `client_id`.
    assert _whoami(client, _cognito()).status_code == 401
