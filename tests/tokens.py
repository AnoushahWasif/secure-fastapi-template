"""The test identity provider: its URLs, its keys, its key set, and tokens signed with them."""

import base64
import hashlib
import hmac
import json
import time
from typing import Any, Literal

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.hazmat.primitives.asymmetric.types import PublicKeyTypes
from jwt.algorithms import ECAlgorithm, RSAAlgorithm

from app.auth import KeySet, TokenVerifier
from app.settings import Settings

ISSUER = "https://issuer.test/pool-1"
AUDIENCE = "notes-api"
JWKS_URL = f"{ISSUER}/.well-known/jwks.json"
KID = "test-key-1"

# Generated once per test run: slow enough (tens of ms each) that per-test keys would add up.
SIGNING_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
EC_KEY = ec.generate_private_key(ec.SECP256R1())


def settings_for(environment: Literal["local", "test", "production"] = "test") -> Settings:
    return Settings(environment=environment, oidc_issuer=ISSUER, oidc_audience=AUDIENCE, oidc_jwks_url=JWKS_URL)


def jwk(public_key: PublicKeyTypes, kid: str = KID, **fields: str) -> dict[str, Any]:
    if isinstance(public_key, ec.EllipticCurvePublicKey):
        entry = dict(ECAlgorithm.to_jwk(public_key, as_dict=True))
    elif isinstance(public_key, rsa.RSAPublicKey):
        entry = dict(RSAAlgorithm.to_jwk(public_key, as_dict=True))
    else:
        raise TypeError(type(public_key).__name__)
    return {**entry, "kid": kid, **fields}


def jwks(*keys: dict[str, Any]) -> dict[str, Any]:
    return {"keys": list(keys) or [jwk(SIGNING_KEY.public_key(), use="sig", alg="RS256")]}


def verifier() -> TokenVerifier:
    return TokenVerifier(ISSUER, AUDIENCE, KeySet(JWKS_URL, fetch=lambda _url: jwks()))


def claims(**overrides: Any) -> dict[str, Any]:
    """Valid claims for alice, with overrides; an override of None drops the claim."""
    now = int(time.time())
    base = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": "alice-sub",
        "scope": "notes/read notes/write test/read",
        "iat": now,
        "exp": now + 300,
    }
    return {k: v for k, v in (base | overrides).items() if v is not None}


def mint(key: rsa.RSAPrivateKey = SIGNING_KEY, kid: str | None = KID, **overrides: Any) -> str:
    return jwt.encode(claims(**overrides), key, algorithm="RS256", headers={"kid": kid} if kid else None)


def _b64(data: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")


def unsigned() -> str:
    """`alg: none`: a token anyone can write."""
    return f"{_b64({'alg': 'none', 'kid': KID})}.{_b64(claims())}."


def hs256_with_public_key() -> str:
    """The classic confusion attack: HMAC keyed with the RSA public key, which the attacker can download."""
    secret = SIGNING_KEY.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    signing_input = f"{_b64({'alg': 'HS256', 'kid': KID})}.{_b64(claims())}"
    signature = hmac.new(secret, signing_input.encode(), hashlib.sha256).digest()
    return f"{signing_input}.{base64.urlsafe_b64encode(signature).decode().rstrip('=')}"
