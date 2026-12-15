import json
import logging
import threading
import time
import urllib.request
from collections.abc import Callable
from typing import Any

from jwt import PyJWK, PyJWKSet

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
