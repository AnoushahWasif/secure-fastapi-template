# Deploying to AWS

Nothing in this repo deploys by itself. CI never has AWS credentials. A deploy is two manual steps:

1. **Bootstrap, once, by hand** from your own machine: budget alarm, state bucket, image repository, and the role
   the deploy workflow uses.
2. **The Deploy workflow**, every time after that: started by hand from `main`, approved by a reviewer, with
   short-lived credentials from GitHub's OIDC token. No access keys are stored in GitHub.

Everything is sized for the AWS free tier. The budget alarm is created before anything else, so you hear about
spend before it adds up. Read [Cost](#cost) first.

## What you need

- An AWS account you're allowed to spend on (a personal one, not your employer's), and a CLI profile for it with
  admin rights, ideally through IAM Identity Center rather than long-lived keys.
- Terraform 1.10 or newer (1.17 is what CI uses).
- Admin rights on the GitHub repository, to create the environment.

Check which account the profile points at before applying anything:

```bash
export AWS_PROFILE=your-profile
aws sts get-caller-identity --query Account --output text
```

## 1. Bootstrap (once)

```bash
cd infra/bootstrap
cp terraform.tfvars.example terraform.tfvars   # git-ignored: set budget_email and github_repository
terraform init
terraform plan -out=bootstrap.tfplan
terraform apply bootstrap.tfplan
terraform output
```

The budget alarm sends a confirmation email to `budget_email`. Confirm it, or the alarm goes nowhere.

If the account already has GitHub's OIDC provider (from another project), set `create_github_oidc_provider = false`.
An account can only have one.

The bootstrap state stays in `infra/bootstrap/terraform.tfstate` on your machine (git-ignored). It holds no
secrets, only resource names and ARNs, but keep a copy: without it, Terraform no longer knows it made these
resources, and you'd have to import them or delete them by hand.

## 2. The `aws` environment on GitHub

The deploy role trusts exactly one thing: a job in this repository's `aws` environment. Set that environment up
so a job can only get there through a reviewer.

In **Settings → Environments → New environment**, name it `aws`, then:

- **Required reviewers:** yourself (and anyone else who may approve a deploy).
- **Deployment branches and tags:** selected branches, `main` only.
- **Environment variables** (variables, not secrets; none of these is secret), from `terraform output`:

| Variable | From |
|---|---|
| `AWS_DEPLOY_ROLE_ARN` | `deploy_role_arn` |
| `AWS_REGION` | the region you bootstrapped in (`eu-west-2` by default) |
| `ECR_REPOSITORY_URL` | `ecr_repository_url` |
| `TF_STATE_BUCKET` | `state_bucket` |
| `APP_PERMISSIONS_BOUNDARY_ARN` | `app_permissions_boundary_arn` |

## 3. Deploy

**Actions → Deploy → Run workflow** on `main`, then approve the run when GitHub asks.

| Job | AWS access | What it does |
|---|---|---|
| `build` | none | Builds the image, runs `ci/check_image.sh` and Trivy, and hands the image tarball on |
| `deploy` | the deploy role, for at most an hour | Pushes the image tagged with the commit, plans and applies `infra/service` with the image **by digest**, then calls the live API: `/health` must answer and `/v1/notes` without a token must be 401 |

The build runs in a job with no credentials on purpose. Building runs code from outside the repo (the base image,
apt, pip), and anything that went wrong there would have nothing to take.

The URL is in the run's log and in `terraform output api_url` (from `infra/service`, after
`terraform init -backend-config="bucket=<state bucket>"`).

### Getting a token

Users are created by an admin only; nobody can sign themselves up.

```bash
aws cognito-idp admin-create-user --user-pool-id <pool id> --username you@example.com
```

Then sign in with the authorization code flow and PKCE against `login_domain`, with `client_id` from the outputs.
The access token carries `notes/read` and `notes/write`.

## What the deploy role can and can't do

The role is in [`infra/bootstrap/github.tf`](../infra/bootstrap/github.tf), and
[`infra/bootstrap/tests`](../infra/bootstrap/tests) pins the rules below:

- Only the `aws` environment of this repository can assume it. A branch, a pull request or a fork gets a
  different OIDC subject and is refused.
- Every action is named. No action is a wildcard.
- Resources are named by the project prefix wherever AWS allows it. API Gateway is limited to the region, because
  HTTP API ids are random. Cognito is limited to user pools tagged with the project's name.
- It can create the app's Lambda role only with the permissions boundary attached. It can't change or remove
  the boundary, or touch its own role. So a stolen deploy session can't hand the app more than its own table,
  its own logs and X-Ray.

The permission lists are hand-written against what `infra/service` creates. If an apply fails with
`AccessDenied`, add that one named action to the matching statement and apply the bootstrap again. Never add a
wildcard.

## Cost

With the defaults, a demo with little traffic stays inside the free tier:

| Service | Free tier | Set to |
|---|---|---|
| Lambda | 1M requests, 400,000 GB-s a month (always free) | 512 MB |
| API Gateway HTTP API | 1M calls a month for the first 12 months | throttled to 10 a second |
| DynamoDB | 25 read and 25 write units (always free) | 5 and 5, provisioned |
| Cognito | 10,000 monthly active users (Lite and Essentials tiers) | admin-created users only |
| ECR | 500 MB a month for the first 12 months | keeps the last 3 images |
| S3, CloudWatch Logs | small | 30-day log retention |

The "first 12 months" rows are the old free tier. AWS accounts opened since July 2025 get credits instead, so
check the Billing console for what yours has. Past that, or with real traffic, API Gateway and ECR storage cost a
little. The budget alarm emails at 80%
of `budget_limit_usd` (5 USD by default) actual spend, and when the forecast passes 100%.

Two things this template doesn't pay for by default: a customer-managed KMS key for the state bucket and for the
table, about 1 USD a month each. Both use AWS-managed encryption instead. See `.trivyignore.yaml` and
`infra/service/storage.tf`.

## Tearing it down

From your machine, with the admin profile:

```bash
cd infra/service
terraform init -backend-config="bucket=<state bucket>"
terraform apply -var deletion_protection=false -var image_uri=<current image> -var permissions_boundary_arn=<arn>
terraform destroy -var deletion_protection=false -var image_uri=<current image> -var permissions_boundary_arn=<arn>

cd ../bootstrap
terraform destroy
```

The table and user pool have deletion protection, so the first apply turns it off before the destroy. The
bootstrap destroy fails while the state bucket or the image repository still holds anything. Empty them first
(the bucket is versioned, so delete every version), and only once the service stack is gone.
