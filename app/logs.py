import json
import logging
import sys
import traceback
from datetime import UTC, datetime
from typing import Any

# Only these fields passed in `extra` reach the log; anything else is dropped, so a token or a
# note's text can't get into the logs by being attached to a record (THREAT_MODEL I2).
ALLOWED_FIELDS = ("request_id", "method", "route", "status", "duration_ms", "owner")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "at": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for field in ALLOWED_FIELDS:
            value = record.__dict__.get(field)
            if value is not None:
                entry[field] = value
        if record.exc_info and record.exc_info[0] is not None:
            # The type and the stack, not the message: exception messages often carry the input that caused them.
            entry["error"] = record.exc_info[0].__name__
            entry["stack"] = "".join(traceback.format_tb(record.exc_info[2]))
        return json.dumps(entry, ensure_ascii=False)


class _JsonHandler(logging.StreamHandler):  # type: ignore[type-arg]
    pass


def configure(level: str) -> None:
    root = logging.getLogger()
    if not any(isinstance(h, _JsonHandler) for h in root.handlers):
        handler = _JsonHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        root.addHandler(handler)
    root.setLevel(level)
    # uvicorn's access log records the full path and query string; ours records the route template instead.
    logging.getLogger("uvicorn.access").disabled = True
