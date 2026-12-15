import http.server
import json
import threading
import urllib.error
from collections.abc import Iterator
from typing import Any

import pytest

from app.auth import MAX_JWKS_BYTES, KeySet, KeySetUnavailableError, fetch_jwks
from tests.tokens import EC_KEY, JWKS_URL, KID, OTHER_KEY, SIGNING_KEY, jwk, jwks


class FakeIssuer:
    """Serves whatever key set the test sets, counts fetches, and can be switched off."""

    def __init__(self, document: dict[str, Any] | None = None) -> None:
        self.document = jwks() if document is None else document
        self.fetches = 0
        self.down = False

    def __call__(self, url: str) -> dict[str, Any]:
        assert url == JWKS_URL
        self.fetches += 1
        if self.down:
            raise urllib.error.URLError("connection refused")
        return self.document


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def issuer() -> FakeIssuer:
    return FakeIssuer()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def keys(issuer: FakeIssuer, clock: Clock) -> KeySet:
    return KeySet(JWKS_URL, fetch=issuer, clock=clock)


def test_keys_are_fetched_once_then_served_from_the_cache(keys: KeySet, issuer: FakeIssuer) -> None:
    assert keys.get(KID) is not None
    assert keys.get(KID) is not None
    assert issuer.fetches == 1


def test_unknown_kids_refetch_at_most_once_a_minute(keys: KeySet, issuer: FakeIssuer, clock: Clock) -> None:
    keys.get(KID)
    for i in range(20):
        assert keys.get(f"forged-{i}") is None
    assert issuer.fetches == 1

    clock.now += 59
    keys.get("forged-again")
    assert issuer.fetches == 1

    clock.now += 1
    keys.get("forged-again")
    keys.get("forged-once-more")
    assert issuer.fetches == 2


def test_a_rotated_key_is_picked_up_by_the_refetch(keys: KeySet, issuer: FakeIssuer, clock: Clock) -> None:
    keys.get(KID)
    issuer.document = jwks(jwk(OTHER_KEY.public_key(), kid="test-key-2"))
    clock.now += 60

    assert keys.get("test-key-2") is not None
    assert keys.get(KID) is None


def test_keys_are_refreshed_after_an_hour_even_if_the_kid_is_known(
    keys: KeySet, issuer: FakeIssuer, clock: Clock
) -> None:
    keys.get(KID)
    clock.now += 3599
    keys.get(KID)
    assert issuer.fetches == 1

    clock.now += 1
    keys.get(KID)
    assert issuer.fetches == 2


def test_with_the_issuer_down_and_nothing_cached_no_token_can_be_checked(
    keys: KeySet, issuer: FakeIssuer, clock: Clock
) -> None:
    issuer.down = True

    with pytest.raises(KeySetUnavailableError):
        keys.get(KID)
    with pytest.raises(KeySetUnavailableError):
        keys.get(KID)
    assert issuer.fetches == 1

    issuer.down = False
    clock.now += 60
    assert keys.get(KID) is not None


def test_with_the_issuer_down_the_cached_keys_stay_in_use(keys: KeySet, issuer: FakeIssuer, clock: Clock) -> None:
    keys.get(KID)
    issuer.down = True
    clock.now += 3600

    assert keys.get(KID) is not None
    assert issuer.fetches == 2


@pytest.mark.parametrize(
    "document",
    [
        {},
        {"keys": []},
        {"keys": "not a list"},
        {"keys": [{"kty": "RSA", "kid": KID}]},
        jwks(jwk(SIGNING_KEY.public_key(), use="enc")),
        jwks(jwk(EC_KEY.public_key())),
        jwks({k: v for k, v in jwk(SIGNING_KEY.public_key()).items() if k != "kid"}),
    ],
    ids=["empty", "no-keys", "keys-not-a-list", "rsa-without-n-and-e", "encryption-key", "ec-key", "no-kid"],
)
def test_a_key_set_with_no_usable_rsa_signing_key_counts_as_unavailable(document: dict[str, Any]) -> None:
    keys = KeySet(JWKS_URL, fetch=FakeIssuer(document))

    with pytest.raises(KeySetUnavailableError):
        keys.get(KID)


def test_unusable_entries_are_skipped_and_the_rest_kept(issuer: FakeIssuer) -> None:
    issuer.document = jwks(jwk(EC_KEY.public_key(), kid="ec"), jwk(SIGNING_KEY.public_key()))
    keys = KeySet(JWKS_URL, fetch=issuer)

    assert keys.get(KID) is not None
    assert keys.get("ec") is None


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        routes = {
            "/jwks": (200, json.dumps(jwks()).encode()),
            "/huge": (200, b" " * (MAX_JWKS_BYTES + 1)),
            "/list": (200, b"[]"),
        }
        if self.path == "/moved":
            self.send_response(302)
            self.send_header("Location", "/jwks")
            self.end_headers()
            return
        status, body = routes[self.path]
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        pass


@pytest.fixture(scope="module")
def server() -> Iterator[str]:
    """A real HTTP server on loopback, to check fetch_jwks end to end."""
    httpd = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    httpd.server_close()


def test_fetch_jwks_reads_the_key_set(server: str) -> None:
    assert fetch_jwks(f"{server}/jwks") == jwks()


def test_fetch_jwks_refuses_an_oversized_key_set(server: str) -> None:
    with pytest.raises(ValueError, match="over"):
        fetch_jwks(f"{server}/huge")


def test_fetch_jwks_refuses_json_that_isnt_an_object(server: str) -> None:
    with pytest.raises(ValueError, match="object"):
        fetch_jwks(f"{server}/list")


def test_fetch_jwks_doesnt_follow_redirects(server: str) -> None:
    with pytest.raises(urllib.error.HTTPError, match="302"):
        fetch_jwks(f"{server}/moved")


def test_fetch_jwks_only_speaks_http() -> None:
    with pytest.raises(urllib.error.URLError, match="unknown url type"):
        fetch_jwks("file:///etc/passwd")
