import json
import logging
import threading
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any, Literal

import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWK, PyJWKSet
from starlette.exceptions import HTTPException

from app.settings import Settings

# Never read from the token header: a token can't pick a weaker algorithm, `none`, or HS256 keyed with our
# public key (THREAT_MODEL S1).
ALGORITHMS = ["RS256"]
LEEWAY_SECONDS = 30
MAX_TOKEN_BYTES = 8 * 1024
MAX_JWKS_BYTES = 64 * 1024
FETCH_TIMEOUT_SECONDS = 5

log = logging.getLogger(__name__)


class KeySetUnavailableError(Exception):
    """The issuer's keys couldn't be fetched and none are cached, so no token can be checked."""


# Only http and https, and no redirect handler: a 3xx is an error, so an https key URL can't be bounced
# somewhere else. The scheme itself is checked in Settings.
_opener = urllib.request.OpenerDirector()
for _handler in (urllib.request.HTTPSHandler(), urllib.request.HTTPHandler()):
    _opener.add_handler(_handler)
_opener.add_handler(urllib.request.HTTPDefaultErrorHandler())
_opener.add_handler(urllib.request.UnknownHandler())
_opener.add_handler(urllib.request.HTTPErrorProcessor())


def fetch_jwks(url: str) -> dict[str, Any]:
    with _opener.open(url, timeout=FETCH_TIMEOUT_SECONDS) as response:
        raw = response.read(MAX_JWKS_BYTES + 1)
    if len(raw) > MAX_JWKS_BYTES:
        raise ValueError(f"the key set is over {MAX_JWKS_BYTES} bytes")
    document = json.loads(raw)
    if not isinstance(document, dict):
        raise ValueError("the key set isn't a JSON object")
    return document


class KeySet:
    """The issuer's signing keys, cached for `max_age` seconds.

    A token with a `kid` we don't know can mean the issuer rotated its keys, so it triggers a refetch, but at
    most one attempt every `min_interval` seconds: forged tokens with random `kid`s can't make us hammer the
    issuer (ARCHITECTURE decision 3). If a refetch fails, the keys we already have stay in use.
    """

    def __init__(
        self,
        url: str,
        fetch: Callable[[str], dict[str, Any]] = fetch_jwks,
        clock: Callable[[], float] = time.monotonic,
        max_age: float = 3600,
        min_interval: float = 60,
    ) -> None:
        self._url = url
        self._fetch = fetch
        self._clock = clock
        self._max_age = max_age
        self._min_interval = min_interval
        self._lock = threading.Lock()
        self._keys: dict[str, PyJWK] = {}
        self._fetched_at: float | None = None
        self._attempted_at: float | None = None

    def get(self, kid: str) -> PyJWK | None:
        with self._lock:
            now = self._clock()
            stale = self._fetched_at is None or now - self._fetched_at >= self._max_age
            may_try = self._attempted_at is None or now - self._attempted_at >= self._min_interval
            if (stale or kid not in self._keys) and may_try:
                self._refresh(now)
            if self._fetched_at is None:
                raise KeySetUnavailableError
            return self._keys.get(kid)

    def _refresh(self, now: float) -> None:
        self._attempted_at = now
        try:
            keys = _signing_keys(self._fetch(self._url))
        except Exception:
            log.warning("Couldn't fetch the issuer's keys", exc_info=True)
            return
        self._keys = keys
        self._fetched_at = now


def _signing_keys(document: dict[str, Any]) -> dict[str, PyJWK]:
    # PyJWKSet skips entries it can't parse. Of the rest, only RSA signing keys with a kid are any use to us.
    keys = {
        key.key_id: key
        for key in PyJWKSet.from_dict(document).keys
        if key.key_id and key.key_type == "RSA" and key.public_key_use in (None, "sig")
    }
    if not keys:
        raise ValueError("the key set has no RSA signing keys")
    return keys


@dataclass(frozen=True)
class Principal:
    subject: str
    scopes: frozenset[str]


class TokenVerifier:
    def __init__(
        self, issuer: str, audience: str, keys: KeySet, audience_claim: Literal["aud", "client_id"] = "aud"
    ) -> None:
        self._issuer = issuer
        self._audience = audience
        self._keys = keys
        self._audience_claim = audience_claim

    @classmethod
    def from_settings(cls, settings: Settings) -> "TokenVerifier":
        return cls(
            settings.oidc_issuer,
            settings.oidc_audience,
            KeySet(settings.oidc_jwks_url),
            settings.oidc_audience_claim,
        )

    def verify(self, token: str) -> Principal:
        """Raises jwt.InvalidTokenError for any token we shouldn't trust, KeySetUnavailableError if we can't tell."""
        if len(token) > MAX_TOKEN_BYTES:
            raise jwt.InvalidTokenError("token too long")
        kid = jwt.get_unverified_header(token).get("kid")
        if not isinstance(kid, str):
            raise jwt.InvalidTokenError("no kid")
        key = self._keys.get(kid)
        if key is None:
            raise jwt.InvalidTokenError("unknown kid")
        by_aud = self._audience_claim == "aud"
        claims = jwt.decode(
            token,
            key.key,
            algorithms=ALGORITHMS,
            issuer=self._issuer,
            audience=self._audience if by_aud else None,
            leeway=LEEWAY_SECONDS,
            options={"require": ["exp", "iss", "sub", self._audience_claim], "verify_aud": by_aud},
        )
        # Cognito: the app client is in `client_id`, and `token_use` tells an access token from an ID token. A plain
        # ID token has no `client_id` and already fails the require above; this catches the rest.
        if not by_aud and (claims["client_id"] != self._audience or claims.get("token_use") != "access"):
            raise jwt.InvalidTokenError("wrong client or not an access token")
        subject, scope = claims["sub"], claims.get("scope", "")
        # The subject becomes the owner of every note, so it has to be a real, bounded string.
        if not isinstance(subject, str) or not 1 <= len(subject) <= 255:
            raise jwt.InvalidTokenError("bad sub")
        if not isinstance(scope, str):
            raise jwt.InvalidTokenError("bad scope")
        return Principal(subject=subject, scopes=frozenset(scope.split()))


_bearer = HTTPBearer(auto_error=False)


class Scope:
    """A route's auth check: `Annotated[Principal, Depends(Scope("notes/read"))]`.

    Every route except the public ones must have one; tests/test_routes.py fails on a route without it
    (THREAT_MODEL E1).
    """

    def __init__(self, scope: str) -> None:
        self.scope = scope

    def __call__(
        self, request: Request, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]
    ) -> Principal:
        if credentials is None:
            raise HTTPException(401, "Sign-in required", headers={"WWW-Authenticate": "Bearer"})
        verifier: TokenVerifier = request.app.state.token_verifier
        try:
            principal = verifier.verify(credentials.credentials)
        except KeySetUnavailableError:
            raise HTTPException(503, "Sign-in isn't available right now") from None
        except jwt.InvalidTokenError as error:
            # Why it failed goes to the log, not to the caller: telling a forger which check caught them helps
            # them fix the forgery. Semgrep reads "Token" here as a credential; only the exception's class name is
            # logged, and test_auth.py checks the token never reaches the logs.
            # nosemgrep: python.lang.security.audit.logging.logger-credential-leak.python-logger-credential-disclosure
            log.info("Token refused: %s", type(error).__name__)
            raise HTTPException(
                401, "The token isn't valid", headers={"WWW-Authenticate": 'Bearer error="invalid_token"'}
            ) from None
        if self.scope not in principal.scopes:
            raise HTTPException(
                403,
                "The token doesn't allow this",
                headers={"WWW-Authenticate": f'Bearer error="insufficient_scope", scope="{self.scope}"'},
            )
        return principal
