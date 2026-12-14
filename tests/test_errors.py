import asyncio
from collections.abc import Callable, Coroutine
from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from starlette.responses import Response

from app.errors import http_error, validation_error


def test_an_unknown_route_is_a_problem_with_the_status_phrase(client: TestClient) -> None:
    response = client.get("/nowhere")

    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["title"] == "Not Found"
    assert response.json()["status"] == 404


def test_a_validation_error_names_the_field_but_never_echoes_the_value(client: TestClient) -> None:
    response = client.post("/_test/echo", json={"name": "a-secret-value", "owner": "someone-else"})

    assert response.status_code == 422
    fields = {error["field"] for error in response.json()["errors"]}
    assert fields == {"body.name", "body.owner"}
    assert "a-secret-value" not in response.text
    assert "someone-else" not in response.text


def test_a_body_that_isnt_json_is_a_validation_problem(client: TestClient) -> None:
    response = client.post("/_test/echo", content=b"{not json", headers={"content-type": "application/json"})

    assert response.status_code == 422
    assert response.json()["title"] == "The request isn't valid"


@pytest.mark.parametrize("handler", [http_error, validation_error])
def test_a_handler_given_the_wrong_exception_refuses_it(
    handler: Callable[[Request, Exception], Coroutine[Any, Any, Response]],
) -> None:
    request = Request({"type": "http", "method": "GET", "headers": [], "state": {}})

    with pytest.raises(TypeError):
        asyncio.run(handler(request, ValueError("x")))
