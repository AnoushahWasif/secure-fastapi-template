import logging
from collections.abc import Iterator

import pytest
from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, Field

from app.logs import _JsonHandler
from app.main import create_app
from app.settings import Settings

PLANTED_SECRET = "planted-secret-7f3a"


class Echo(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=5)


def build_app(settings: Settings | None = None) -> FastAPI:
    """The real app plus routes that only exist in tests, to reach the error paths."""
    app = create_app(settings or Settings(environment="test"))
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

    app.include_router(router)
    return app


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(build_app()) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def _no_stdout_log_handler() -> Iterator[None]:
    # create_app adds a handler bound to the stdout of the moment; drop it so it can't outlive pytest's capture.
    yield
    root = logging.getLogger()
    root.handlers = [h for h in root.handlers if not isinstance(h, _JsonHandler)]
