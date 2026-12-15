# secure-fastapi-template

A GitHub template for a small Python API that ships with its security checks already working: tests, scans of the code, dependencies, container and infrastructure, and a deploy to AWS that costs nothing until you choose to run it.

**Status:** work in progress, day 6 of 8. The design is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and the threat model in [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md).

So far:
- **Notes API:** create, list (paged), get and delete. Each route needs a bearer token with the right scope, and a test fails if a route is added without one.
- **Token checks:** tokens are checked against the issuer's public keys: RS256 only, plus issuer, audience, expiry and not-before.
- **Owner-only access:** every read and delete is scoped to the token's subject, and another user's note is a 404, the same as a missing one.
- **Safe errors and logging:** errors say nothing internal, every response gets security headers, request bodies are capped at 64 KB, and logs only write allow-listed fields.
- **Container:** one image for local runs and Lambda (AWS Lambda Web Adapter), on a slim base pinned by digest. It runs as a non-root user, works with a read-only filesystem and all capabilities dropped, and has no pip. CI checks all of that on every PR.
- **Blocking scans in CI:** every one fails the build on a finding. They run from images pinned by digest, which Dependabot keeps current after a 7-day cooldown.

Still to come: Terraform and the AWS deploy.

## Security checks in CI

| Check | Fails on | Ignores go in |
|---|---|---|
| ruff (incl. bandit rules), mypy `--strict`, pytest with a 90% coverage floor | any error | inline, with a reason |
| Gitleaks, full git history | any secret | `.gitleaksignore` |
| Semgrep (`p/python`, `p/owasp-top-ten`, `p/secrets`) | any finding | `# nosemgrep: <rule>` with a reason |
| pip-audit on `requirements.txt` | any known vulnerability | none so far |
| Trivy on the built image | HIGH or CRITICAL with a fix, or a secret in a layer | `.trivyignore.yaml`, with an expiry date |
| Image checks (`ci/check_image.sh`) | root user, writable code, pip or dev tools in the image, failing read-only | none |
| Compose smoke test (`ci/smoke_compose.sh`) | the API misbehaving through the real containers | none |
| OWASP ZAP API scan, signed in with a dev token | any WARN or FAIL | `ci/zap/rules.tsv` |

Each run also uploads a CycloneDX SBOM of the image and the ZAP report.

When the scanners first ran, they found 17 things:
- **Semgrep (6):** no Dependabot cooldown (one finding for each of the 4 ecosystems), and a 2048-bit dev key; all fixed. A log line was read as logging a credential; it only logs the error type, so it's marked as a false positive.
- **Gitleaks (1):** a deliberately fake secret in the log tests, ignored by fingerprint.
- **Trivy (9):** HIGH CVEs in the base image's glibc, OpenSSL and zstd. Debian had fixes the image hadn't picked up yet, so the build now applies them.
- **ZAP (1):** a missing `Cross-Origin-Resource-Policy` header; added.

## Quick start

Needs [uv](https://docs.astral.sh/uv/) and Python 3.12.

```
make install   # uv sync --locked
make check     # ruff, mypy --strict, pytest with a 90% coverage floor
```

To try the API locally you need Docker. `compose.yaml` starts the app, DynamoDB Local (in memory) and `scripts/dev_idp.py`, a stand-in identity provider that signs a token for anyone who asks. The app only trusts it when `APP_ENVIRONMENT=local`. Everything listens on 127.0.0.1 only.

```
docker compose up --build
TOKEN=$(curl -s -X POST localhost:9000/token -d '{"sub": "alice", "scope": "notes:read notes:write"}' | jq -r .access_token)
curl -s -X POST localhost:8000/v1/notes -H "Authorization: Bearer $TOKEN" -H "content-type: application/json" -d '{"title": "hello"}'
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
