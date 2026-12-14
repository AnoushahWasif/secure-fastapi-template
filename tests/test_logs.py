import json
import logging
import sys

import pytest
from fastapi.testclient import TestClient

from app import logs
from app.logs import JsonFormatter, _JsonHandler
from tests.conftest import PLANTED_SECRET


def _record(**extra: object) -> logging.LogRecord:
    record = logging.LogRecord("app.test", logging.INFO, __file__, 1, "hello", None, None)
    record.__dict__.update(extra)
    return record


def test_only_allow_listed_fields_are_written() -> None:
    line = json.loads(JsonFormatter().format(_record(request_id="r1", status=200, authorization=PLANTED_SECRET)))

    assert line["request_id"] == "r1"
    assert line["status"] == 200
    assert "authorization" not in line
    assert PLANTED_SECRET not in json.dumps(line)


def test_an_exception_is_logged_by_type_and_stack_without_its_message() -> None:
    record = _record()
    try:
        raise ValueError(PLANTED_SECRET)
    except ValueError:
        record.exc_info = sys.exc_info()

    line = json.loads(JsonFormatter().format(record))

    assert line["error"] == "ValueError"
    assert "test_logs.py" in line["stack"]
    assert PLANTED_SECRET not in json.dumps(line)


def test_each_request_is_logged_once_by_route_template(client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="app.request"):
        response = client.get("/health")

    [record] = [r for r in caplog.records if r.name == "app.request"]
    line = json.loads(JsonFormatter().format(record))
    assert line["request_id"] == response.headers["x-request-id"]
    assert (line["method"], line["route"], line["status"]) == ("GET", "/health", 200)
    assert line["duration_ms"] >= 0


def test_a_planted_token_and_body_never_reach_the_logs(client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG):
        client.post("/_test/echo", json={"name": PLANTED_SECRET}, headers={"Authorization": f"Bearer {PLANTED_SECRET}"})
        client.get("/_test/boom", headers={"Authorization": f"Bearer {PLANTED_SECRET}"})

    written = "\n".join(JsonFormatter().format(r) for r in caplog.records)
    assert "Unhandled error" in written
    assert PLANTED_SECRET not in written


def test_configuring_twice_adds_one_handler_and_silences_uvicorns_access_log() -> None:
    logs.configure("INFO")
    logs.configure("WARNING")

    root = logging.getLogger()
    assert sum(isinstance(h, _JsonHandler) for h in root.handlers) == 1
    assert root.level == logging.WARNING
    assert logging.getLogger("uvicorn.access").disabled
