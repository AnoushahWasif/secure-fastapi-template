import json
import logging
import time
import uuid

from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.errors import PROBLEM_JSON, problem_body

# Enough for the largest valid note (10,000 characters, up to 4 bytes each) with room to spare.
MAX_BODY_BYTES = 64 * 1024

SECURITY_HEADERS = (
    (b"cache-control", b"no-store"),
    (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'"),
    # Other sites can't load our responses as an image or script (no-cors), which closes Spectre-style reads of
    # them. Doesn't affect API clients calling us directly.
    (b"cross-origin-resource-policy", b"same-origin"),
    (b"referrer-policy", b"no-referrer"),
    (b"strict-transport-security", b"max-age=63072000; includeSubDomains"),
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
)

log = logging.getLogger("app.request")


class EdgeMiddleware:
    """What every request gets, whatever the route does: a request id, a body size limit, security
    headers, one access log line, and a 500 that says nothing internal when something breaks."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # With its dashes: 32 characters in a row can hold a run of digits that scanners take for a card number.
        request_id = str(uuid.uuid4())
        scope.setdefault("state", {})["request_id"] = request_id
        started = time.perf_counter()
        status = 500
        response_started = False

        async def send_with_headers(message: Message) -> None:
            nonlocal status, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status = message["status"]
                headers = list(message.get("headers", []))
                present = {name.lower() for name, _ in headers}
                headers += [(name, value) for name, value in SECURITY_HEADERS if name not in present]
                headers.append((b"x-request-id", request_id.encode()))
                message = {**message, "headers": headers}
            await send(message)

        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > MAX_BODY_BYTES:
                    # An HTTPException, so FastAPI reports it as itself rather than as a body it couldn't parse.
                    raise HTTPException(413, "The request body is too large")
            return message

        try:
            if _declared_length(scope) > MAX_BODY_BYTES:
                await _send_problem(send_with_headers, 413, "The request body is too large", request_id)
            else:
                await self.app(scope, limited_receive, send_with_headers)
        except Exception:
            log.exception("Unhandled error", extra={"request_id": request_id})
            if not response_started:
                await _send_problem(send_with_headers, 500, "Something went wrong", request_id)
        finally:
            route = scope.get("route")
            log.info(
                "request",
                extra={
                    "request_id": request_id,
                    "method": scope["method"],
                    "route": getattr(route, "path", None),
                    "status": status,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                },
            )


def _declared_length(scope: Scope) -> int:
    for name, value in scope["headers"]:
        if name == b"content-length":
            try:
                return int(value)
            except ValueError:
                # Not a number: let the server reject it as a bad request.
                return 0
    return 0


async def _send_problem(send: Send, status: int, title: str, request_id: str) -> None:
    body = json.dumps(problem_body(status, title, request_id)).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", PROBLEM_JSON.encode()), (b"content-length", str(len(body)).encode())],
        }
    )
    await send({"type": "http.response.body", "body": body})
