# Architecture

## Context

Every new Python API needs the same security work before it does anything useful: input limits, auth, safe errors, a non-root container, scanners in CI, least-privilege cloud access. Teams copy it from the last project, half of it drifts, and the checks that were meant to block a bad merge end up as warnings nobody reads.

This repo is a GitHub template that has all of it working on day one. "Use this template" gives a small FastAPI service with a green pipeline, and every check in that pipeline fails the build when it finds something. A checklist (`docs/SECURE_SDLC.md`) says what each control is, which file or CI job enforces it, and which ones are left to people.

**Who uses it:** a developer starting a small API who wants to deploy to AWS without paying until they choose to.

**What it isn't:** a framework. There's no generator, no plugin system and no options to switch checks off. You delete what you don't need, like any other code.

## Goals

- A sample service small enough to read in ten minutes and real enough to show the patterns: validated input, auth with scopes, object-level access checks, safe errors.
- Every control enforced by a test or a CI job, not just described.
- Free by default. CI never creates anything on AWS. Deploying is a manual step with a budget alarm in place first.
- Each control mapped to the CSSLP domains, so the checklist doubles as study notes.

**Not goals:** a web frontend, multi-region, a WAF (about $5 a month plus per-request fees, so it's documented as an option, not built), and support for every database.

## Components

| Component | What it does | Tech |
|-----------|--------------|------|
| `app/` | The API: settings, routes, auth, storage. Named `app` so a project made from the template doesn't need renaming | Python 3.12, FastAPI, Pydantic v2, pydantic-settings |
| Sample resource | Notes owned by the signed-in user: create, list (paged), get, delete. Small, but it shows object-level authorization, which is the most common API flaw (OWASP API1) | FastAPI router + a repository class |
| Storage | One DynamoDB table, keyed by owner then note id | boto3; moto in tests; DynamoDB Local in compose |
| Auth | Checks OIDC bearer tokens against the issuer's published keys (JWKS). Any provider works; the Terraform sets up Cognito | PyJWT |
| Container | One image for local runs and Lambda | `python:3.12-slim` pinned by digest, AWS Lambda Web Adapter |
| `infra/` | Lambda from the image, HTTP API, DynamoDB, Cognito, IAM, log group, budget alarm | Terraform |
| CI | Lint, types, tests, then the security jobs listed below | GitHub Actions |
| Deploy | Manual workflow, AWS access through GitHub OIDC (no stored keys), approval required | GitHub Actions environment |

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

## Data flow: creating a note

1. The client sends `POST /v1/notes` with `Authorization: Bearer <token>` and a JSON body.
2. API Gateway throttles (a set rate and burst for the whole API) and passes the request to Lambda. The Web Adapter turns the Lambda event back into an HTTP request, so FastAPI runs unchanged.
3. The auth dependency checks the token: signature against the issuer's keys, an allowed algorithm (RS256 only), issuer, audience, expiry, not-before. The `sub` claim becomes the owner. The route needs the `notes/write` scope.
4. Pydantic checks the body: a title of 1 to 200 characters, a body of up to 10,000, no extra fields.
5. The repository writes the item with `owner = sub`. Every read and delete queries by owner, so another user's note id returns 404, the same as a missing one.
6. The response has security headers set by middleware. Errors are problem-details JSON with a request id and nothing internal.

## Decisions

**1. Lambda from a container image, behind an HTTP API.**
- Options:
  - ECS Fargate behind an ALB: the ALB alone is about $16 a month.
  - App Runner: no free tier.
  - Lambda with a zip package: the local and cloud builds would differ.
- Why: Lambda and HTTP APIs have free tiers that cover a demo. The AWS Lambda Web Adapter lets the same image run under uvicorn locally and on Lambda, so what CI scans is what runs.
- Cost: ECR storage is free for 500 MB a month for the first 12 months, then about $0.10 per GB a month. The deploy keeps the last 3 images.

**2. DynamoDB with small provisioned capacity.**
- Options: PostgreSQL on RDS (not free after 12 months, and it needs a VPC); SQLite (Lambda's disk doesn't last).
- Why: 25 GB and 25 read and write units are always free on provisioned capacity. On-demand isn't in the always-free tier, so the table uses 5 read and 5 write units.
- Tests use moto, which is quick and needs no network. Compose uses DynamoDB Local, so a local run behaves like the real thing.

**3. OIDC bearer tokens, checked in the app.**
- Options:
  - API Gateway's JWT authorizer: it can't be tested locally, and the app would have to trust a header.
  - API keys: no user identity, so no per-user notes.
  - Cookie sessions: for browsers, and they need CSRF protection.
- Why: checking in the app keeps one code path for local and cloud runs, and the tests cover it.
- Checks:
  - Algorithms come from a fixed list (RS256), never from the token header.
  - Keys are cached. An unknown `kid` triggers at most one refetch a minute, so forged tokens can't make the app hammer the issuer.
  - Keys come over https only (plain http is allowed in local runs, for the dev identity provider), and the fetch doesn't follow redirects.
  - The token's `sub` becomes the note owner, so it must be a string of 1 to 255 characters.
  - Cognito access tokens have no `aud`. With `APP_OIDC_AUDIENCE_CLAIM=client_id`, the token's `client_id` must be the app client's id and `token_use` must be `access`, so an ID token for the same client is refused. A pre-token-generation Lambda that adds `aud` was the other option, but it means one more function to run and pay for.
  - Scopes are `notes/read` and `notes/write`. Cognito always writes custom scopes as `<resource server>/<scope>`, so `notes:read` couldn't be issued by it at all.
- Local runs: `scripts/dev_idp.py` serves a dev key set and mints tokens. It speaks plain http, and outside local runs the app only accepts https issuer and key URLs, so it refuses to start pointed at the dev one.

**4. Authorization by owner in the query, not after it.**
- Why: filtering after the read is easy to forget in one route. A repository that can only query within an owner can't return someone else's note.
- A test tries every route with another user's token.

**5. Problem-details errors with a request id.**
- Why: a stack trace or SQL in an error helps an attacker more than a user.
- An unexpected error is logged with the request id and returned as a 500 with only that id.
- Validation errors name the field but don't echo the value.

**6. A slim Debian base pinned by digest, run as non-root, with a read-only root filesystem.**
- Options:
  - Distroless Python: it pins its own Python version, which drifts from the one we test on.
  - Chainguard: the free tag is `latest` only.
  - Alpine: musl causes trouble with wheels.
- Why: Dependabot bumps the digest. Trivy fails the build on fixable HIGH or CRITICAL vulnerabilities, so a stale base can't sneak through.

**7. Every scanner blocks.**
- Why: a scanner that only warns is noise. Each finding is either fixed or written into an ignore file with a reason and an expiry date, so ignoring is visible and temporary.

| Job | Tool | Fails on |
|-----|------|----------|
| Lint, types, tests | ruff (incl. its bandit `S` rules), mypy `--strict`, pytest with a 90% coverage floor | any error, coverage below 90% |
| Secrets | Gitleaks over the full history | any finding |
| SAST | Semgrep (`p/python`, `p/owasp-top-ten`, `p/secrets`) | any finding |
| Dependencies | pip-audit on the locked requirements | any known vulnerability |
| Image | Trivy | HIGH or CRITICAL with a fix |
| SBOM | Trivy, CycloneDX | (attached to the run, not a gate) |
| IaC | `terraform fmt -check`, `terraform validate`, Trivy config | any misconfiguration of HIGH or above |
| DAST | OWASP ZAP API scan against the container from compose, using the OpenAPI document and a dev token | any WARN or FAIL not in its rules file |

**8. GitHub Actions hardening.**
- Every action is pinned to a commit SHA, and Dependabot updates them.
- Each workflow gets `permissions: contents: read`, and a job only gets more if it needs it.
- No `pull_request_target`.

**9. Deploy only by hand, through GitHub OIDC.**
- How:
  - The IAM role trusts this repo's `aws` environment only, and that environment needs a reviewer.
  - The role can manage this stack's resources by name prefix, not `*`.
  - Terraform state lives in an S3 bucket with native lock files (Terraform 1.10+), so there's no DynamoDB lock table.
- Why: a template that deploys on push would cost someone money the first time they push.
- The budget alarm is the first thing applied, before any other resource.

**10. No settings for switching security off.**
- Why: a `DISABLE_AUTH` flag is exactly the thing that ends up `true` in production. Local runs use the dev identity provider instead.

## The checklist

`docs/SECURE_SDLC.md` lists each control with:
- the CSSLP domain it belongs to: concepts, requirements, architecture and design, implementation, testing, lifecycle management, deployment and operations, supply chain;
- where it's enforced: a file, test or CI job;
- whether it's automated or left to a person, such as reviewing a threat model change.

## Plan

| Day | Work |
|-----|------|
| 1 | This document and the threat model |
| 2 | App skeleton: settings, health route, error handler, security headers, structured logs; uv, ruff, mypy, pytest |
| 3 | Notes: Pydantic limits, DynamoDB repository, moto tests, paging |
| 4 | Auth: JWKS token checks, scopes, the dev identity provider; tests for bad, expired, wrong-audience and `alg: none` tokens |
| 5 | Container: Dockerfile, Web Adapter, compose with DynamoDB Local |
| 6 | CI security jobs, ZAP API scan |
| 7 | Terraform, with fmt, validate and the config scan in CI; nothing applied |
| 8 | Deploy workflow with GitHub OIDC (applied once, with her approval), the checklist, README |
