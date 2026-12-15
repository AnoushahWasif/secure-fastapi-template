from typing import Any

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError

from app.settings import Settings
from scripts import create_local_table
from tests.tokens import ISSUER, JWKS_URL

LOCAL = Settings(environment="local", dynamodb_endpoint_url="http://dynamodb:8000")


class FakeCreate:
    def __init__(self, *outcomes: Exception | None) -> None:
        self.outcomes = list(outcomes)
        self.calls = 0

    def __call__(self, resource: Any, name: str) -> None:
        assert name == "notes"
        self.calls += 1
        outcome = self.outcomes.pop(0) if self.outcomes else None
        if outcome is not None:
            raise outcome


@pytest.fixture
def create(monkeypatch: pytest.MonkeyPatch, aws: None) -> FakeCreate:
    fake = FakeCreate()
    monkeypatch.setattr(create_local_table, "create_table", fake)
    return fake


def _client_error(code: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": ""}}, "CreateTable")


def test_it_creates_the_table_in_dynamodb_local(create: FakeCreate) -> None:
    assert create_local_table.main(LOCAL) == 0
    assert create.calls == 1


@pytest.mark.parametrize(
    "settings",
    [
        Settings(environment="local"),
        Settings(
            environment="production",
            dynamodb_endpoint_url="http://dynamodb:8000",
            oidc_issuer=ISSUER,
            oidc_jwks_url=JWKS_URL,
        ),
    ],
    ids=["no-endpoint", "production"],
)
def test_it_refuses_anything_but_dynamodb_local(create: FakeCreate, settings: Settings) -> None:
    assert create_local_table.main(settings) == 2
    assert create.calls == 0


def test_a_table_that_already_exists_is_fine(create: FakeCreate) -> None:
    create.outcomes = [_client_error("ResourceInUseException")]

    assert create_local_table.main(LOCAL) == 0


def test_it_waits_for_dynamodb_local_to_start(create: FakeCreate) -> None:
    down = EndpointConnectionError(endpoint_url="http://dynamodb:8000")
    create.outcomes = [down, down, None]

    assert create_local_table.main(LOCAL, wait=0) == 0
    assert create.calls == 3


def test_it_gives_up_if_dynamodb_local_never_answers(create: FakeCreate) -> None:
    create.outcomes = [EndpointConnectionError(endpoint_url="http://dynamodb:8000")] * 3

    assert create_local_table.main(LOCAL, attempts=3, wait=0) == 1


def test_other_errors_are_not_hidden(create: FakeCreate) -> None:
    create.outcomes = [_client_error("AccessDeniedException")]

    with pytest.raises(ClientError):
        create_local_table.main(LOCAL)
