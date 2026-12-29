# Threat model

STRIDE over the deployed service and the pipeline that builds it. Each mitigation names where it's enforced, so a change that drops one fails something.

## Assets

| Asset | Why someone wants it | What losing it costs |
|-------|----------------------|----------------------|
| Users' notes | Read or change someone else's data | Confidentiality and integrity |
| Trust in tokens | A forged token is any user, with any scope | Everything below |
| The AWS deploy role | Create resources, read data, run up a bill | Money and data |
| The build (dependencies, base image, actions) | Code that runs in CI and in production | Everything |
| Logs | Tokens or personal data in them | Confidentiality |

## Trust boundaries

- **TB1:** the internet to API Gateway and the app. Every request is untrusted.
- **TB2:** the app to the identity provider's key set (JWKS). The keys are trusted only from the configured issuer URL, over HTTPS.
- **TB3:** the app to DynamoDB, through the Lambda role.
- **TB4:** GitHub Actions to AWS, through OIDC.
- **TB5:** third-party code into the build: PyPI packages, the base image, GitHub Actions.

## Threats

| ID | Threat | Boundary | Mitigation | Enforced by |
|----|--------|----------|------------|-------------|
| S1 | A forged or altered token | TB1 | Signature checked against the issuer's keys. RS256 only, so `alg: none` and HS256-with-the-public-key fail. Issuer, audience, expiry and not-before checked | Auth tests, one per bad token |
| S2 | A token meant for another app, or an ID token used as an access token | TB1 | The audience must be this API's: `aud`, or for Cognito `client_id` plus `token_use: access` | Auth test |
| S3 | Keys fetched from a place the attacker controls | TB2 | The JWKS URL comes from settings, not from the token. HTTPS only outside local runs | Settings validation test |
| S4 | The dev identity provider trusted in production | TB2 | The dev issuer is plain http, and startup refuses an http issuer or key URL unless `APP_ENVIRONMENT=local` | Settings test; `ci/check_image.sh` |
| S5 | A stolen deploy credential | TB4 | No stored keys: GitHub OIDC with short-lived credentials. The role trusts one repo and one environment, and that environment needs a reviewer | Trust policy in `infra/bootstrap/github.tf`, pinned by `infra/bootstrap/tests` |
| T1 | Changing someone else's note by guessing its id | TB1, TB3 | Every query is within the caller's owner key, so another user's id returns 404 | A test that calls every route with a second user's token |
| T2 | Over-posting fields such as `owner` | TB1 | Request models forbid extra fields. The owner always comes from the token | Model tests |
| T3 | A poisoned dependency, base image or action | TB5 | Locked dependency versions, image pinned by digest, actions pinned by SHA, Dependabot updates, pip-audit and Trivy gates, SBOM per build | CI jobs; `tests/test_check_images.py`, `tests/test_check_workflows.py` |
| R1 | A user denies deleting a note | TB1 | Structured logs with request id, owner (`sub`), route and outcome, kept 30 days | Logging test; log retention in Terraform |
| I1 | Internals in errors | TB1 | Problem-details errors with only a request id. Validation errors name the field, not its value | Error handler tests |
| I2 | Tokens or note text in logs | All | The logger never records headers or bodies, only an allow-list of fields | A test that plants a token and searches the logs |
| I3 | Reading notes through a list endpoint | TB1 | Listing is by owner, paged, at most 50 per page. The page token is opaque and bound to the owner | Repository tests |
| I4 | Browser-side leaks if a browser calls the API | TB1 | Security headers on every response, errors included (`nosniff`, `no-store`, `default-src 'none'`, no referrer, no framing). No Swagger or ReDoc pages, since they load scripts from a CDN; the OpenAPI document is served outside production only. No CORS unless origins are configured | Header tests |
| D1 | Request floods | TB1 | API Gateway throttling (10 a second, bursts of 20). Lambda reserved concurrency can cap the bill, but it's off by default: new accounts often have a concurrency quota of 10, and AWS refuses a reservation that leaves fewer than 10 | `infra/service/tests` |
| D2 | Huge or deeply nested bodies | TB1 | A body size limit before parsing, and length limits on every field | Model and middleware tests |
| D3 | A run-away AWS bill | TB4 | A budget alarm applied before anything else. CI never applies | Terraform order; workflow review |
| E1 | A missing scope check on a new route | TB1 | Routes declare scopes through one dependency. A test lists every route and fails if one has no auth | Route inventory test |
| E2 | The Lambda role reaching more than its table | TB3 | The role allows only the item actions on this table's ARN, plus its own log group and X-Ray. A permissions boundary caps it at that even if the deploy role writes more | `infra/service/lambda.tf`; the boundary pinned by `infra/bootstrap/tests` |
| E3 | A pull request that steals CI secrets | TB4, TB5 | No `pull_request_target`, read-only top-level permissions, `id-token: write` only on a job with an environment, actions pinned by SHA, and the deploy only from the protected environment | `tests/test_check_workflows.py`; actionlint |

## Known limits

- **No WAF.** It's about $5 a month before traffic, so it's an option in the docs, not built. Throttling is per API, not per caller, so one client can use up the limit for everyone.
- **ZAP's scan is shallow.** It finds missing headers and obvious injection, not logic flaws like T1. Those are covered by tests.
- **A template can't stop its users removing checks.** The checklist says what each one guards against, so removing one is a choice someone can see in review.
- **DynamoDB Local isn't DynamoDB.** It skips IAM and some limits, so the IAM policy is only proven by a deploy.
- **Revoked tokens stay valid until they expire.** Keep access tokens short (Cognito's default is 1 hour).
