#!/usr/bin/env bash
# Format, validate, test and misconfiguration-scan every Terraform stack under infra/. Nothing here talks to AWS:
# `init -backend=false` only downloads the provider, checked against the hashes in .terraform.lock.hcl.
set -euo pipefail

tf() { docker compose -f ci/compose.yaml run --rm terraform "$@"; }

tf fmt -check -recursive -diff infra

for stack in infra/*/; do
  stack=${stack%/}
  echo "== $stack"
  tf -chdir="$stack" init -backend=false -lockfile=readonly -input=false
  tf -chdir="$stack" validate
  # Mock-provider tests: offline, no credentials, nothing created.
  if [[ -d $stack/tests ]]; then
    tf -chdir="$stack" test
  fi
done

# HIGH or above fails. Accepted findings go in .trivyignore.yaml under `misconfigurations`, with a reason.
docker compose -f ci/compose.yaml run --rm trivy config --severity HIGH,CRITICAL --exit-code 1 \
  --ignorefile .trivyignore.yaml infra
