import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.middleware import MAX_BODY_BYTES, SECURITY_HEADERS, _declared_length
from tests.conftest import PLANTED_SECRET


@pytest.mark.parametrize(
    ("method", "path", "body", "status"),
    [
        ("GET", "/health", None, 200),
        ("GET", "/nowhere", None, 404),
        ("POST", "/_test/echo", b'{"name": "far too long"}', 422),
        ("GET", "/_test/boom", None, 500),
        ("POST", "/_test/raw", b"x" * (MAX_BODY_BYTES + 1), 413),
    ],
)
def test_every_response_gets_the_security_headers_and_a_request_id(
    client: TestClient, method: str, path: str, body: bytes | None, status: int
) -> None:
    response = client.request(method, path, content=body, headers={"content-type": "application/json"})

    assert response.status_code == status
    for name, value in SECURITY_HEADERS:
        assert response.headers[name.decode()] == value.decode()
    # Spelled out as well as looped over, so dropping a header from the tuple fails here.
    assert response.headers["cross-origin-resource-policy"] == "same-origin"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert str(uuid.UUID(response.headers["x-request-id"])) == response.headers["x-request-id"]


def test_a_problem_carries_the_same_request_id_as_its_header(client: TestClient) -> None:
    first, second = client.get("/nowhere"), client.get("/nowhere")

    assert first.json()["request_id"] == first.headers["x-request-id"]
    assert first.headers["x-request-id"] != second.headers["x-request-id"]


def test_an_unexpected_error_says_nothing_but_its_request_id(client: TestClient) -> None:
    response = client.get("/_test/boom")

    assert response.headers["content-type"] == "application/problem+json"
    assert response.json() == {
        "type": "about:blank",
        "title": "Something went wrong",
        "status": 500,
        "request_id": response.headers["x-request-id"],
    }
    assert PLANTED_SECRET not in response.text


def test_a_declared_length_over_the_limit_is_refused_before_the_route_reads_it(client: TestClient) -> None:
    response = client.post("/_test/raw", content=b"x" * (MAX_BODY_BYTES + 1))

    assert response.status_code == 413
    assert response.json()["title"] == "The request body is too large"


def test_a_streamed_body_without_a_length_is_cut_off_at_the_limit(client: TestClient) -> None:
    def chunks() -> Iterator[bytes]:
        for _ in range(MAX_BODY_BYTES // 1024 + 1):
            yield b"x" * 1024

    response = client.post("/_test/raw", content=chunks())

    assert response.status_code == 413
    assert response.headers["content-type"] == "application/problem+json"


def test_a_body_at_exactly_the_limit_is_accepted(client: TestClient) -> None:
    response = client.post("/_test/raw", content=b"x" * MAX_BODY_BYTES)

    assert response.json() == {"size": MAX_BODY_BYTES}


def test_a_header_the_route_sets_is_kept(client: TestClient) -> None:
    response = client.get("/_test/cached")

    assert response.headers["cache-control"] == "max-age=60"


@pytest.mark.parametrize(
    ("headers", "expected"),
    [([], 0), ([(b"content-length", b"12")], 12), ([(b"content-length", b"twelve")], 0)],
)
def test_declared_length(headers: list[tuple[bytes, bytes]], expected: int) -> None:
    assert _declared_length({"type": "http", "headers": headers}) == expected


@pytest.mark.parametrize("path", ["/health%0A", "/openapi.json%0A", "/v1/notes%0A", "/_test/cached%0A"])
def test_a_path_with_a_newline_on_the_end_is_not_the_route(client: TestClient, path: str) -> None:
    # Starlette matched these until 1.11.1. A proxy or WAF rule for the exact path wouldn't have.
    assert client.get(path).status_code == 404
