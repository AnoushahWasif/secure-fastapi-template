from http import HTTPStatus
from typing import Any

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

PROBLEM_JSON = "application/problem+json"


def problem_body(
    status: int, title: str, request_id: str, errors: list[dict[str, str]] | None = None
) -> dict[str, Any]:
    """RFC 9457 problem details. Only the status, a title and the request id: nothing about the internals."""
    body: dict[str, Any] = {"type": "about:blank", "title": title, "status": status, "request_id": request_id}
    if errors is not None:
        body["errors"] = errors
    return body


def _request_id(request: Request) -> str:
    return str(getattr(request.state, "request_id", ""))


async def http_error(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, HTTPException):
        raise TypeError(type(exc).__name__)
    title = exc.detail if isinstance(exc.detail, str) else HTTPStatus(exc.status_code).phrase
    return JSONResponse(
        problem_body(exc.status_code, title, _request_id(request)),
        status_code=exc.status_code,
        headers=exc.headers,
        media_type=PROBLEM_JSON,
    )


async def validation_error(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, RequestValidationError):
        raise TypeError(type(exc).__name__)
    # The field and what's wrong with it, never the value that was sent: it could be a password or a token.
    errors = [
        {"field": ".".join(str(part) for part in error["loc"]), "problem": str(error["msg"])} for error in exc.errors()
    ]
    return JSONResponse(
        problem_body(422, "The request isn't valid", _request_id(request), errors),
        status_code=422,
        media_type=PROBLEM_JSON,
    )
