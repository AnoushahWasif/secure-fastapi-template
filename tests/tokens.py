"""The test identity provider: its URLs, its keys and its key set."""

from typing import Any, Literal

from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.hazmat.primitives.asymmetric.types import PublicKeyTypes
from jwt.algorithms import ECAlgorithm, RSAAlgorithm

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
