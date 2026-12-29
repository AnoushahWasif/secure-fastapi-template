# No `# syntax=` line: it would download BuildKit's Dockerfile parser by tag, and the built-in one is enough here.

# Every image is pinned by digest (tests/test_check_images.py). Dependabot bumps the digests, and Trivy fails the
# build on a fixable HIGH or CRITICAL, so a stale base can't stay in unnoticed (ARCHITECTURE decision 6).
ARG PYTHON=python:3.12.16-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
ARG LAMBDA_ADAPTER=public.ecr.aws/awsguru/aws-lambda-adapter:1.1.0@sha256:17cfd08eff1dfea3f6a9a1e9c65fdac80aa4919b6085e746615530f43f57d2f1

FROM ${LAMBDA_ADAPTER} AS lambda-adapter

# Dependencies only, from the hash-locked export. Wheels only, so no package's build script runs here.
FROM ${PYTHON} AS deps
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
COPY requirements.txt /tmp/requirements.txt
RUN python -m venv --without-pip /venv \
 && python -m pip --python /venv/bin/python install --quiet --require-hashes --no-deps --only-binary=:all: \
    -r /tmp/requirements.txt

FROM ${PYTHON} AS base
# Debian's security fixes land days before the official Python image is rebuilt, so apply them here. Two builds
# can then differ in their Debian packages; the digest pins the starting point and each run's SBOM records the rest.
# pip isn't needed at run time, and every package left in the image is one more for the scanner to flag.
RUN apt-get update \
 && apt-get upgrade --yes --no-install-recommends \
 && rm -rf /var/lib/apt/lists/* \
 && python -m pip uninstall --yes --quiet --root-user-action=ignore pip \
 && useradd --uid 10001 --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin app
COPY --from=deps /venv /venv
ENV PATH=/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
# Owned by root and not writable by the app user, so a bug in the app can't rewrite the app.
COPY app ./app
RUN python -m compileall -q app

# Compose only: the dev identity provider and the local table setup. A separate target, so the token mint never
# ships in the app image.
FROM base AS dev-tools
COPY scripts/__init__.py scripts/dev_idp.py scripts/create_local_table.py ./scripts/
USER 10001
EXPOSE 9000
CMD ["python", "-m", "scripts.dev_idp", "--host", "0.0.0.0"]

# The default target. On Lambda the adapter starts as an extension and passes each event to uvicorn as an HTTP
# request; anywhere else it sits unused and uvicorn serves directly.
FROM base AS app
COPY --from=lambda-adapter /lambda-adapter /opt/extensions/lambda-adapter
ENV PORT=8000 AWS_LWA_PORT=8000 AWS_LWA_READINESS_CHECK_PATH=/health
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=5s --timeout=3s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"]
# No access log from uvicorn (the app writes its own, with only allow-listed fields) and no `server: uvicorn`.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-server-header"]
