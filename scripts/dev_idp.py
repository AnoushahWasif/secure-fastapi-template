"""A stand-in identity provider for local runs. Never for anything real: it signs a token for anyone who asks.

It serves its public key at /.well-known/jwks.json and mints tokens at POST /token. The signing key lives in
memory and changes on every start. It speaks plain http, which the app's settings only accept when
APP_ENVIRONMENT=local, so a test or production run can't be pointed at it (THREAT_MODEL S4).

    uv run python scripts/dev_idp.py
    curl -s -X POST localhost:9000/token -d '{"sub": "alice", "scope": "notes:read notes:write"}'
"""

import argparse
import json
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, cast

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from app.settings import DEV_ISSUER

TOKEN_SECONDS = 15 * 60
MAX_REQUEST_BYTES = 4096
DEFAULT_SCOPE = "notes:read notes:write"


class DevIdentityProvider(ThreadingHTTPServer):
    def __init__(self, address: tuple[str, int], issuer: str = DEV_ISSUER, audience: str = "notes-api") -> None:
        super().__init__(address, _Handler)
        self.issuer = issuer
        self.audience = audience
        self._key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        self._kid = uuid.uuid4().hex

    def jwks(self) -> dict[str, Any]:
        public = RSAAlgorithm.to_jwk(self._key.public_key(), as_dict=True)
        return {"keys": [{**public, "kid": self._kid, "use": "sig", "alg": "RS256"}]}

    def mint(self, subject: str, scope: str) -> str:
        now = int(time.time())
        claims = {
            "iss": self.issuer,
            "aud": self.audience,
            "sub": subject,
            "scope": scope,
            "iat": now,
            "exp": now + TOKEN_SECONDS,
            "jti": uuid.uuid4().hex,
        }
        return jwt.encode(claims, self._key, algorithm="RS256", headers={"kid": self._kid})


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path != "/.well-known/jwks.json":
            self._send(404, {"error": "not_found"})
            return
        self._send(200, self._idp.jwks())

    def do_POST(self) -> None:
        if self.path != "/token":
            self._send(404, {"error": "not_found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send(400, {"error": "invalid_request"})
            return
        if not 0 <= length <= MAX_REQUEST_BYTES:
            self._send(413, {"error": "request_too_large"})
            return
        try:
            request = json.loads(self.rfile.read(length))
        except ValueError:
            request = None
        subject = request.get("sub") if isinstance(request, dict) else None
        scope = request.get("scope", DEFAULT_SCOPE) if isinstance(request, dict) else None
        # The same limits the app puts on `sub`, so a token from here never fails for a reason a real one wouldn't.
        if not isinstance(subject, str) or not 1 <= len(subject) <= 255 or not isinstance(scope, str):
            self._send(400, {"error": "invalid_request", "hint": 'send {"sub": "alice", "scope": "notes:read"}'})
            return
        token = self._idp.mint(subject, scope)
        self._send(200, {"access_token": token, "token_type": "Bearer", "expires_in": TOKEN_SECONDS})

    @property
    def _idp(self) -> DevIdentityProvider:
        return cast(DevIdentityProvider, self.server)

    def _send(self, status: int, body: dict[str, Any]) -> None:
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--host", default="127.0.0.1", help="0.0.0.0 only inside a container")
    parser.add_argument("--port", type=int, default=9000)
    parser.add_argument("--issuer", default=DEV_ISSUER, help="must match APP_OIDC_ISSUER")
    parser.add_argument("--audience", default="notes-api", help="must match APP_OIDC_AUDIENCE")
    args = parser.parse_args()
    server = DevIdentityProvider((args.host, args.port), args.issuer, args.audience)
    print(
        f"Dev identity provider on http://{args.host}:{args.port}, issuer {args.issuer}. Local runs only.", flush=True
    )
    server.serve_forever()


if __name__ == "__main__":
    main()
