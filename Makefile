.PHONY: install lint types test check run idp requirements audit

install:
	uv sync --locked

lint:
	uv run ruff check .
	uv run ruff format --check .

types:
	uv run mypy app tests scripts

test:
	uv run pytest

check: lint types test

run:
	uv run uvicorn app.main:app --reload --port 8000

idp:
	uv run python scripts/dev_idp.py

# What the image installs: runtime dependencies only, each with its hashes.
requirements:
	uv export --locked --no-dev --no-emit-project --format requirements-txt -o requirements.txt -q

# Known vulnerabilities in exactly what the image installs.
audit:
	uv run pip-audit -r requirements.txt --require-hashes --disable-pip --strict --progress-spinner off
