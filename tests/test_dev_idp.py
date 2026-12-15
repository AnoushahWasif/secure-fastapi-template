import http.client
import json
import threading
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.auth import TokenVerifier
from app.notes.repository import NotesRepository
from app.routes.notes import notes_repository
from app.settings import DEV_ISSUER, Settings
from scripts.dev_idp import MAX_REQUEST_BYTES, DevIdentityProvider
from tests.conftest import build_app


def _start(idp: DevIdentityProvider) -> threading.Thread:
    thread = threading.Thread(target=idp.serve_forever, daemon=True)
    thread.start()
    return thread


# One per module: each start generates a 3072-bit key, and the server keeps no state between requests.
@pytest.fixture(scope="module")
def idp() -> Iterator[DevIdentityProvider]:
    server = DevIdentityProvider(("127.0.0.1", 0))
    _start(server)
    yield server
    server.shutdown()
    server.server_close()


def _call(idp: DevIdentityProvider, method: str, path: str, body: bytes | None = None) -> tuple[int, Any]:
    connection = http.client.HTTPConnection("127.0.0.1", idp.server_port, timeout=5)
    try:
        connection.request(method, path, body=body)
        response = connection.getresponse()
        return response.status, json.loads(response.read())
    finally:
        connection.close()


def _token(idp: DevIdentityProvider, **request: Any) -> str:
    status, body = _call(idp, "POST", "/token", json.dumps({"sub": "alice", **request}).encode())
    assert status == 200
    token: str = body["access_token"]
    return token


def _local_app(idp: DevIdentityProvider, notes: NotesRepository) -> TestClient:
    settings = Settings(environment="local", oidc_jwks_url=f"http://127.0.0.1:{idp.server_port}/.well-known/jwks.json")
    app = build_app(settings, TokenVerifier.from_settings(settings))
    app.dependency_overrides[notes_repository] = lambda: notes
    return TestClient(app)


def test_a_dev_token_works_against_a_local_app_end_to_end(idp: DevIdentityProvider, notes: NotesRepository) -> None:
    with _local_app(idp, notes) as client:
        headers = {"Authorization": f"Bearer {_token(idp)}"}
        created = client.post("/v1/notes", json={"title": "from the dev idp"}, headers=headers)
        listed = client.get("/v1/notes", headers=headers)

    assert created.status_code == 201
    assert [n["title"] for n in listed.json()["items"]] == ["from the dev idp"]


def test_the_scope_asked_for_is_the_scope_granted(idp: DevIdentityProvider, notes: NotesRepository) -> None:
    with _local_app(idp, notes) as client:
        headers = {"Authorization": f"Bearer {_token(idp, scope='notes:read')}"}

        assert client.get("/v1/notes", headers=headers).status_code == 200
        assert client.post("/v1/notes", json={"title": "x"}, headers=headers).status_code == 403


def test_a_token_from_before_a_restart_is_no_longer_valid(idp: DevIdentityProvider, notes: NotesRepository) -> None:
    restarted = DevIdentityProvider(("127.0.0.1", 0))
    _start(restarted)
    try:
        with _local_app(restarted, notes) as client:
            response = client.get("/v1/notes", headers={"Authorization": f"Bearer {_token(idp)}"})
    finally:
        restarted.shutdown()
        restarted.server_close()

    assert response.status_code == 401


def test_the_key_set_has_one_rsa_signing_key(idp: DevIdentityProvider) -> None:
    status, body = _call(idp, "GET", "/.well-known/jwks.json")

    assert status == 200
    [key] = body["keys"]
    assert (key["kty"], key["use"], key["alg"]) == ("RSA", "sig", "RS256")
    assert "d" not in key


def test_tokens_carry_the_dev_issuer_and_a_short_expiry(idp: DevIdentityProvider) -> None:
    status, body = _call(idp, "POST", "/token", b'{"sub": "alice"}')

    assert status == 200
    assert body["token_type"] == "Bearer"
    assert body["expires_in"] == 900
    assert idp.issuer == DEV_ISSUER


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"not json",
        b"[]",
        b"{}",
        b'{"sub": ""}',
        b'{"sub": 42}',
        json.dumps({"sub": "x" * 256}).encode(),
        b'{"sub": "alice", "scope": ["notes:read"]}',
    ],
    ids=["empty", "not-json", "list", "no-sub", "empty-sub", "sub-not-string", "oversized-sub", "scope-not-string"],
)
def test_a_bad_token_request_is_a_400(idp: DevIdentityProvider, body: bytes) -> None:
    status, response = _call(idp, "POST", "/token", body)

    assert status == 400
    assert response["error"] == "invalid_request"


def test_an_oversized_token_request_is_refused_unread(idp: DevIdentityProvider) -> None:
    status, _ = _call(idp, "POST", "/token", b"x" * (MAX_REQUEST_BYTES + 1))

    assert status == 413


@pytest.mark.parametrize(("method", "path"), [("GET", "/token"), ("POST", "/.well-known/jwks.json"), ("GET", "/")])
def test_anything_else_is_a_404(idp: DevIdentityProvider, method: str, path: str) -> None:
    assert _call(idp, method, path)[0] == 404
