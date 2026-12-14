import uuid

import pytest

from app.notes.ids import is_note_id, new_note_id


def test_an_id_is_a_version_7_uuid_with_the_rfc_variant() -> None:
    parsed = uuid.UUID(new_note_id())

    assert parsed.version == 7
    assert parsed.variant == uuid.RFC_4122


def test_ids_sort_by_the_time_they_were_made() -> None:
    earlier, later = new_note_id(now_ms=1_000), new_note_id(now_ms=2_000)

    assert earlier < later
    assert int(uuid.UUID(later).hex[:12], 16) == 2_000


def test_two_ids_in_the_same_millisecond_differ() -> None:
    assert new_note_id(now_ms=5) != new_note_id(now_ms=5)


@pytest.mark.parametrize(
    "value",
    [
        "",
        str(uuid.uuid4()),
        new_note_id().upper(),
        new_note_id() + "\n",
        "../../etc/passwd",
        "0193b8a2-1c3d-7e4f-8a5b-6c7d8e9f0a1b' OR '1'='1",
    ],
)
def test_anything_but_a_lower_case_uuidv7_is_not_a_note_id(value: str) -> None:
    assert not is_note_id(value)
