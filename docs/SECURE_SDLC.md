# Secure SDLC checklist

Every security control in this template, grouped by the eight CSSLP domains. Each row says where the control is
enforced, and whether a machine checks it on every change or it's left to a person.

- **CI** fails the build when the control breaks.
- **Test** means a pytest or `terraform test` case, which also runs in CI.
- **Person** means nothing checks it automatically, so someone has to in review.

If you remove a control, remove its row too, so the gap shows up in review.

## 1. Secure software concepts

| Control | Where | Checked by |
|---|---|---|
| Least privilege everywhere: the CI token is read-only, the Lambda role reaches its own table and logs, and the deploy role uses named actions on named resources | `ci.yml`, `infra/service/lambda.tf`, `infra/bootstrap/github.tf` | Test (`tests/test_check_workflows.py`, `infra/bootstrap/tests`) |
| Defence in depth on IAM: a permissions boundary caps the app role even if the deploy role writes too much into it | `infra/bootstrap/github.tf` | Test |
| Fail closed: if the key set can't be fetched, requests get 503, never a pass. Unknown settings and unknown environments stop startup | `app/auth.py`, `app/settings.py` | Test |
| No switch that turns security off. There is no `DISABLE_AUTH`; local runs use a dev identity provider instead | ARCHITECTURE decision 10 | Person |
| Secure defaults: production mode is the deployed default, `deletion_protection` is on, and the API is throttled | `infra/service/` | Test |

## 2. Secure software lifecycle management

| Control | Where | Checked by |
|---|---|---|
| Architecture and threat model agreed before code | `docs/ARCHITECTURE.md`, `docs/THREAT_MODEL.md` | Person |
| Every threat names the file or test that enforces its mitigation | `docs/THREAT_MODEL.md` | Person |
| Each change goes through an issue, a branch and a pull request with green CI | repository settings | Person |
| Accepted findings expire, and come back as failures on that date | `.trivyignore.yaml` (`expired_at`) | CI |
| Every accepted finding gives its reason next to it | `.trivyignore.yaml`, `.gitleaksignore`, `nosemgrep` comments | Person |

## 3. Secure software requirements

| Control | Where | Checked by |
|---|---|---|
| Every route needs a token, and a route-to-scope map is pinned; a new route without a scope fails | `tests/test_routes.py` | Test |
| Notes belong to whoever's token made them; another user's note is a 404 on every route | `tests/test_notes_routes.py` | Test |
| Logs keep who did what (R1): request id, `sub`, route template, status, kept 30 days | `app/logs.py`, `infra/service/logs.tf` | Test |
| Spend has a ceiling: the budget alarm is applied before anything that costs money | `infra/bootstrap/budget.tf` | Test |

## 4. Secure software architecture and design

| Control | Where | Checked by |
|---|---|---|
| Tokens: RS256 only, keys from the configured issuer only, `iss`, audience, `exp` and `nbf` checked, 30 s leeway | `app/auth.py` | Test (one per bad token, `alg: none` and HS256 with the public key included) |
| Cognito access tokens: `client_id` must be this app and `token_use` must be `access`, so ID tokens are refused | `app/auth.py` | Test |
| Keys fetched over HTTPS only outside local runs, no redirects, at most 64 KB, cached and refetched at most once a minute | `app/auth.py`, `app/settings.py` | Test |
| The dev identity provider is refused outside local runs | `app/settings.py` | Test |
| Owner always from the token, never from the body; extra fields refused | `app/notes/models.py`, `app/routes/notes.py` | Test |
| Page tokens are opaque and bound to their owner; one that's been changed is a 400 | `app/notes/repository.py` | Test |
| Trust boundaries and STRIDE per boundary | `docs/THREAT_MODEL.md` | Person |

## 5. Secure software implementation

| Control | Where | Checked by |
|---|---|---|
| Errors are problem details with a request id; no stack traces, and a validation error names the field without echoing its value | `app/errors.py` | Test |
| Body size limit before parsing, for declared and streamed bodies | `app/middleware.py` | Test |
| Security headers on every response, errors included | `app/middleware.py` | Test, and ZAP in CI |
| Logs are an allow-list of fields; a planted token and body never reach them | `app/logs.py` | Test |
| No docs pages; the OpenAPI document only outside production | `app/main.py` | Test |
| Lint with ruff's security rules (bandit's checks), and mypy in strict mode | `pyproject.toml` | CI (`check`) |
| SAST: Semgrep with the Python, OWASP Top 10 and secrets rule sets | `ci/compose.yaml` | CI (`sast`) |
| Secrets: Gitleaks over the full history of every branch | `ci/compose.yaml` | CI (`secrets`) |

## 6. Secure software testing

| Control | Where | Checked by |
|---|---|---|
| Abuse cases as unit tests: forged, expired, wrong-audience and wrong-type tokens, other users' ids, oversized bodies, tampered page tokens | `tests/` | CI (`check`) |
| Coverage must stay at 90% or more (it's at 100%) | `pyproject.toml` | CI |
| Infrastructure tests against a mock AWS: who can assume the deploy role, no wildcard actions, the boundary required and fixed, images by digest only | `infra/*/tests` | CI (`iac`) |
| DAST: ZAP API scan of the running container with a working token; any WARN fails | `ci/zap/` | CI (`image`) |
| Smoke tests of the compose stack and of the live API after each deploy | `ci/smoke_compose.sh`, `deploy.yml` | CI / Deploy |
| The image's own checks: uid 10001, app code not writable, no pip and no dev identity provider inside, starts healthy with a read-only filesystem and no capabilities, refuses production with the dev identity provider, no `server` header | `ci/check_image.sh` | CI (`image`) |
| Mutation checks on new guards: switch the guard off and see a test fail | in each pull request | Person |

## 7. Secure software deployment, operations, maintenance

| Control | Where | Checked by |
|---|---|---|
| No stored cloud keys: GitHub OIDC with credentials that last at most an hour | `deploy.yml`, `infra/bootstrap/github.tf` | Test |
| Deploys only by hand, from `main`, in the `aws` environment with a required reviewer | `deploy.yml`, environment settings | Test (`id-token` only with an environment); the reviewer rule is a repository setting, so Person |
| The job holding AWS credentials never builds; it only pushes what the credential-free job built and scanned | `deploy.yml` | Person |
| Lambda runs the image by digest, so what was scanned is what runs | `infra/service/variables.tf` | Test |
| Infrastructure is scanned (Trivy config) and validated on every change; CI never applies | `ci/check_terraform.sh` | CI (`iac`) |
| Logs kept 30 days; access logs carry no headers, so no tokens | `infra/service/logs.tf`, `infra/service/api.tf` | Test |
| Throttling at the API: 10 requests a second, bursts of 20 | `infra/service/api.tf` | Test |
| Tear-down steps, and the cost of what's left running | `docs/DEPLOY.md` | Person |

## 8. Secure software supply chain

| Control | Where | Checked by |
|---|---|---|
| Python dependencies locked with hashes; the image installs from the hash-locked export, which must match the lock | `uv.lock`, `requirements.txt` | CI (`check`) |
| Known vulnerabilities in what the image installs | `make audit` (pip-audit) | CI (`dependencies`) |
| Base images, scanners and tools pinned by digest | `Dockerfile`, `compose.yaml`, `ci/compose.yaml`, `ci/zap/compose.yaml` | Person |
| Actions pinned by commit SHA | `.github/workflows/` | Test |
| Image scanned for fixable HIGH and CRITICAL CVEs and baked-in secrets | Trivy in `ci.yml` and `deploy.yml` | CI |
| SBOM (CycloneDX) for every image build | `ci.yml` | CI (artifact) |
| Updates arrive through Dependabot for Python, actions, Dockerfile and compose images, at least 7 days after release. For Python, that includes the packages that come in with an update | `.github/dependabot.yml`, `exclude-newer` in `pyproject.toml` | CI (Dependabot); a lock edited by hand gets past it |
| Terraform providers checked against the hashes in each stack's lock file | `.terraform.lock.hcl` (`-lockfile=readonly`) | CI (`iac`) |

## Not covered

- **Digest pins in compose files and the Dockerfile** are a review rule, not a test. A tag-only image would get past CI.
- **No WAF and no per-caller rate limit.** The throttle is shared by everyone, so one client can use it all up.
- **Revoked tokens work until they expire**, up to an hour with Cognito's default.
- **MFA is optional** in the user pool; require it before real users sign in.
- **No customer-managed KMS keys.** They cost about 1 USD a month each, so the defaults use AWS-managed encryption.
- **The deploy policy is hand-written**, and it hasn't run against a real account yet. Expect to add a named
  action or two on the first deploy.
