import itertools
import logging
from collections.abc import Iterator
from typing import Annotated

import boto3
import pytest
from fastapi import APIRouter, Depends, FastAPI, Request, Response
from fastapi.testclient import TestClient
from moto import mock_aws
from pydantic import BaseModel, ConfigDict, Field

from app.auth import Principal, Scope, TokenVerifier
from app.logs import _JsonHandler
from app.main import create_app
from app.notes import repository
from app.notes.ids import new_note_id
from app.notes.repository import NotesRepository
from app.notes.storage import create_table
from app.routes.notes import notes_repository
from app.settings import Settings
from tests.tokens import settings_for, verifier

PLANTED_SECRET = "planted-secret-7f3a"


class Echo(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=5)


def build_app(settings: Settings | None = None, token_verifier: TokenVerifier | None = None) -> FastAPI:
    """The real app plus routes that only exist in tests, to reach the error paths."""
    app = create_app(settings or settings_for(), token_verifier or verifier())
    router = APIRouter(prefix="/_test")

    @router.post("/echo")
    async def echo(body: Echo) -> Echo:
        return body

    @router.get("/boom")
    async def boom() -> None:
        raise RuntimeError(PLANTED_SECRET)

    @router.post("/raw")
    async def raw(request: Request) -> dict[str, int]:
        return {"size": len(await request.body())}

    @router.get("/cached")
    async def cached(response: Response) -> dict[str, str]:
        response.headers["Cache-Control"] = "max-age=60"
        return {}

    @router.get("/whoami")
    def whoami(user: Annotated[Principal, Depends(Scope("test/read"))]) -> dict[str, str]:
        return {"subject": user.subject}

    app.include_router(router)
    return app


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(build_app()) as test_client:
        yield test_client


@pytest.fixture
def aws(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Fake AWS in memory: no network, and no real credentials can be picked up by accident."""
    for name, value in {
        "AWS_ACCESS_KEY_ID": "testing",
        "AWS_SECRET_ACCESS_KEY": "testing",
        "AWS_SESSION_TOKEN": "testing",
        "AWS_DEFAULT_REGION": "eu-west-2",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    with mock_aws():
        yield


@pytest.fixture
def notes(aws: None, monkeypatch: pytest.MonkeyPatch) -> NotesRepository:
    # Ids from a clock that ticks once per note, so "newest first" doesn't depend on two creates landing
    # in different milliseconds.
    clock = itertools.count(1_700_000_000_000)
    monkeypatch.setattr(repository, "new_note_id", lambda: new_note_id(now_ms=next(clock)))
    return NotesRepository(create_table(boto3.resource("dynamodb"), "notes"))


@pytest.fixture
def api(notes: NotesRepository) -> Iterator[TestClient]:
    """The app with its notes stored in the moto table from the `notes` fixture."""
    app = build_app()
    app.dependency_overrides[notes_repository] = lambda: notes
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def _no_stdout_log_handler() -> Iterator[None]:
    # create_app adds a handler bound to the stdout of the moment; drop it so it can't outlive pytest's capture.
    yield
    root = logging.getLogger()
    root.handlers = [h for h in root.handlers if not isinstance(h, _JsonHandler)]
