.PHONY: install lint types test check run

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
