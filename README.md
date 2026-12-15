# secure-fastapi-template

A GitHub template for a small Python API that ships with its security checks already working: tests, scans of the code, dependencies, container and infrastructure, and a deploy to AWS that costs nothing until you choose to run it.

**Status:** work in progress, day 4 of 8. The design is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and the threat model in [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md).

So far:
- **Notes API:** create, list (paged), get and delete. Each route needs a bearer token with the right scope, and a test fails if a route is added without one.
- **Token checks:** tokens are checked against the issuer's public keys: RS256 only, plus issuer, audience, expiry and not-before.
- **Owner-only access:** every read and delete is scoped to the token's subject, and another user's note is a 404, the same as a missing one.
- **Safe errors and logging:** errors say nothing internal, every response gets security headers, request bodies are capped at 64 KB, and logs only write allow-listed fields.

Still to come: the container, the security scans and the AWS deploy.

## Quick start

Needs [uv](https://docs.astral.sh/uv/) and Python 3.12.

```
make install   # uv sync --locked
make check     # ruff, mypy --strict, pytest with a 90% coverage floor
```

To try the API locally you need DynamoDB Local; the compose file for that comes on day 5. You also need a token. `scripts/dev_idp.py` is a stand-in identity provider that signs a token for anyone who asks, so the app only trusts it when `APP_ENVIRONMENT=local`:

```
make idp   # terminal 1: http://localhost:9000
make run   # terminal 2: http://localhost:8000
TOKEN=$(curl -s -X POST localhost:9000/token -d '{"sub": "alice", "scope": "notes:read notes:write"}' | jq -r .access_token)
curl -s localhost:8000/v1/notes -H "Authorization: Bearer $TOKEN"
```

| Route | Scope |
|---|---|
| `GET /health` | none |
| `POST /v1/notes` | `notes:write` |
| `GET /v1/notes?limit=20&page_token=...` | `notes:read` |
| `GET /v1/notes/{id}` | `notes:read` |
| `DELETE /v1/notes/{id}` | `notes:write` |

Settings come from `APP_` environment variables; see [.env.example](.env.example). Outside local runs the issuer and key URLs must be https.

## License

[MIT](LICENSE)
