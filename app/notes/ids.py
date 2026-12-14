import os
import re
import time
import uuid

_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\Z")


def new_note_id(now_ms: int | None = None) -> str:
    """A UUIDv7 (RFC 9562): the first 48 bits are the time in milliseconds, so ids sort by creation
    and DynamoDB can list newest first without an index. Two ids in the same millisecond sort randomly."""
    ms = time.time_ns() // 1_000_000 if now_ms is None else now_ms
    value = (ms & ((1 << 48) - 1)) << 80 | int.from_bytes(os.urandom(10), "big")
    value = (value & ~(0xF << 76)) | (0x7 << 76)  # version 7
    value = (value & ~(0x3 << 62)) | (0x2 << 62)  # RFC 9562 variant
    return str(uuid.UUID(int=value))


def is_note_id(value: str) -> bool:
    """Lower-case UUIDv7 only, so nothing else ever reaches a key condition."""
    return _UUID.match(value) is not None
