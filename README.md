# secure-fastapi-template

[![CI](https://github.com/AnoushahWasif/secure-fastapi-template/actions/workflows/ci.yml/badge.svg)](https://github.com/AnoushahWasif/secure-fastapi-template/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

A GitHub template for a small Python API with its security checks already working. "Use this template" gives you a FastAPI service on AWS Lambda, and a pipeline that fails the build on a leaked secret, a vulnerable dependency, a risky line of code, a root container, an IAM wildcard or a missing security header. The AWS deploy is free until you choose to run it.

The service itself is deliberately small: a notes API where each user only ever sees their own notes. The point is everything around it.

## What it looks like

Without a token, with Alice's token, then Bob asking for Alice's note:

```
$ curl -s localhost:8000/v1/notes
{"type":"about:blank","title":"Sign-in required","status":401,"request_id":"e562a1d0-2471-409b-bbd2-391241cc9310"}

$ curl -s -X POST localhost:8000/v1/notes -H "Authorization: Bearer $ALICE" \
    -H "content-type: application/json" -d '{"title": "hello"}'
{"id":"018bcfe5-6800-7422-ab96-7011535db1c6","title":"hello","body":"","created_at":"2026-12-16T08:47:30.022125Z"}

$ curl -s localhost:8000/v1/notes/018bcfe5-6800-7422-ab96-7011535db1c6 -H "Authorization: Bearer $BOB"
{"type":"about:blank","title":"The note doesn't exist","status":404,"request_id":"52d788f7-389f-472e-8b0d-222496296759"}
```

Another user's note is a 404, the same as a note that doesn't exist, so ids can't be probed. Errors carry a request id and nothing else.

## Features

- **Token checks:** bearer tokens are checked against the issuer's public keys: RS256 only, plus issuer, audience, expiry and not-before. Cognito access tokens are checked by `client_id` and `token_use`, so an ID token is refused.
- **Scopes per route:** a test lists every route and fails if one is added without a scope.
- **Owner-only data:** every query is scoped to the token's subject, and page tokens are bound to their owner.
- **Safe errors and logs:** problem-details errors with a request id only. Security headers on every response, request bodies capped at 64 KB, and logs that only write allow-listed fields (a test plants a token and looks for it).
- **Container:** one image for local runs and Lambda (Lambda Web Adapter), on a slim base pinned by digest. It runs as a non-root user, works with a read-only filesystem and all capabilities dropped, and has no pip.
- **Infrastructure as code:** Terraform for Lambda, an HTTP API with throttling, DynamoDB, Cognito, logs and a budget alarm. The Lambda role is least privilege and capped by a permissions boundary.
- **Deploy without stored keys:** a manual workflow assumes an AWS role through GitHub's OIDC token, only from `main`, and only after a reviewer approves the run.

## Security checks

Every check fails the build on a finding. Scanners run from images pinned by digest, and Dependabot keeps them current after a 7-day cooldown.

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
| Terraform fmt, validate, `terraform test`, Trivy config | any error, or a HIGH misconfiguration | `.trivyignore.yaml`, with an expiry date |
| Image pins (`scripts/check_images.py`) | any image in a Dockerfile or compose file without a digest | none |
| actionlint and shellcheck, plus workflow rules (no `pull_request_target`, actions pinned by SHA, OIDC only with an environment) | any finding | none |

Each run also uploads a CycloneDX SBOM of the image and the ZAP report.

[docs/SECURE_SDLC.md](docs/SECURE_SDLC.md) maps every control to the eight CSSLP domains, with where it's enforced and whether CI or a person checks it.

## Stack

Python 3.12, FastAPI, Pydantic, PyJWT, boto3 · uv · Docker with AWS Lambda Web Adapter · AWS Lambda, API Gateway HTTP API, DynamoDB, Cognito, ECR, CloudWatch · Terraform · GitHub Actions

## Architecture

```mermaid
flowchart LR
    C[Client] -->|HTTPS + bearer token| G[API Gateway HTTP API]
    G -->|throttled| L[Lambda: container image<br/>FastAPI + Web Adapter]
    L -->|keys, cached| I[OIDC provider<br/>Cognito by default]
    L -->|own items only| D[(DynamoDB table)]
    L --> W[CloudWatch Logs<br/>30-day retention]
    subgraph CI [GitHub Actions]
      T[lint, types, tests] --> S[Gitleaks, Semgrep, pip-audit]
      S --> B[build image] --> V[Trivy image + SBOM]
      B --> Z[ZAP scan of the running container]
      F[Terraform fmt + validate + Trivy config]
    end
    CI -.->|manual, approved, OIDC role| AWS[(AWS account)]
```

The design and its ten decisions are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), and the STRIDE threat model, where each mitigation names the test that enforces it, is in [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md).

## Quick start

Needs [uv](https://docs.astral.sh/uv/) and Python 3.12.

```
make install   # uv sync --locked
make check     # ruff, mypy --strict, pytest with a 90% coverage floor
```

To try the API locally you need Docker. `compose.yaml` starts the app, DynamoDB Local (in memory) and `scripts/dev_idp.py`, a stand-in identity provider that signs a token for anyone who asks. The app only trusts it when `APP_ENVIRONMENT=local`. Everything listens on 127.0.0.1 only.

```
docker compose up --build
TOKEN=$(curl -s -X POST localhost:9000/token -d '{"sub": "alice", "scope": "notes/read notes/write"}' | jq -r .access_token)
curl -s -X POST localhost:8000/v1/notes -H "Authorization: Bearer $TOKEN" -H "content-type: application/json" -d '{"title": "hello"}'
curl -s localhost:8000/v1/notes -H "Authorization: Bearer $TOKEN"
```

| Route | Scope |
|---|---|
| `GET /health` | none |
| `POST /v1/notes` | `notes/write` |
| `GET /v1/notes?limit=20&page_token=...` | `notes/read` |
| `GET /v1/notes/{id}` | `notes/read` |
| `DELETE /v1/notes/{id}` | `notes/write` |

Settings come from `APP_` environment variables; see [.env.example](.env.example). Outside local runs the issuer and key URLs must be https.

## Deploying to AWS

CI never touches AWS. Deploying is a one-time bootstrap by hand (budget alarm first, then the state bucket, image repository and deploy role), then the manual **Deploy** workflow. [docs/DEPLOY.md](docs/DEPLOY.md) has the steps, the free-tier limits it's sized for, and how to tear it all down.

## Using this template

1. **Use this template** on GitHub, then turn on secret scanning, push protection and Dependabot alerts in the new repository's settings.
2. Rename the service: `name` in `infra/bootstrap/variables.tf` and `infra/service/variables.tf` (the deploy role only reaches resources with that prefix), and `APP_OIDC_AUDIENCE` in `.env.example`.
3. Replace the notes routes with your own. Give every new route a scope with `Scope(...)` and add it to the pinned map in `tests/test_routes.py`.
4. Keep [docs/SECURE_SDLC.md](docs/SECURE_SDLC.md) in step: if you drop a check, drop its row, so the gap shows up in review.

## Structure

```
app/               FastAPI app: settings, auth, errors, logs, middleware, notes
tests/             pytest, incl. route inventory, workflow and image rules
scripts/           dev identity provider, local table set-up, workflow and image rules
infra/bootstrap/   applied once by hand: budget, state bucket, ECR, deploy role
infra/service/     what the Deploy workflow applies: Lambda, API, DynamoDB, Cognito, logs
ci/                image and compose checks, scanner images pinned by digest, ZAP config
docs/              architecture, threat model, secure SDLC checklist, deploy guide
.github/           CI and Deploy workflows, Dependabot
```

## Results

- **272 tests, 100% line coverage** of `app/`, plus 17 Terraform tests against a mock AWS (no credentials, nothing created).
- **CI takes about 2 minutes**, the image job being the longest.
- **The scanners found 20 things when they first ran on this code:**
  - **Semgrep (8):** no Dependabot cooldown (once per ecosystem, 4 findings), a 2048-bit dev key and X-Ray tracing off, all fixed. A log line read as logging a credential (it only logs the error type) is marked as a false positive. A DynamoDB table without a customer-managed KMS key is accepted (below).
  - **Gitleaks (1):** a deliberately fake secret in the log tests, ignored by fingerprint.
  - **Trivy (10):** 9 HIGH CVEs in the base image's glibc, OpenSSL and zstd, where Debian had fixes the image hadn't picked up (the build now applies them), and the state bucket without a KMS key (accepted until June 2027).
  - **ZAP (1):** a missing `Cross-Origin-Resource-Policy` header; added.
- **Guards were mutation-tested:** switching off the Cognito `client_id` check, the IAM boundary condition, or any of the workflow rules makes a test fail.
- **One bug CI didn't catch:** after the scopes were renamed for Cognito, the ZAP step kept asking for the old names. ZAP scanned only 403 pages and stayed green, until I noticed it reading the workflow a day later. The step now fails if its token can't list notes.

## Limitations

- **pip-audit can miss a new advisory.** In December 2026, two high-severity urllib3 fixes had been out for two weeks and it still reported nothing. Dependabot's update PR is what brought them in.
- **Not yet deployed to a real AWS account.** The Terraform is validated, scanned and tested against a mock provider, but the hand-written deploy permissions will likely need an action or two added on the first real run.
- **No WAF and no per-caller rate limit.** The API throttle (10 requests a second) is shared by everyone, so one client can use it all up.
- **Revoked tokens stay valid until they expire**, up to an hour with Cognito's default.
- **MFA is optional** in the user pool; require it before real users sign in.
- **No customer-managed KMS keys.** They cost about 1 USD a month each, so the state bucket and table use AWS-managed encryption.
- **ZAP's scan is shallow:** headers and obvious injection, not logic flaws. Those are covered by tests.

## License

[MIT](LICENSE)
