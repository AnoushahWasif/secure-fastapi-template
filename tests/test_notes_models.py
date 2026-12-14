import pytest
from pydantic import ValidationError

from app.notes.models import NoteIn


def test_text_is_trimmed() -> None:
    note = NoteIn(title="  Groceries  ", body=" milk ")

    assert (note.title, note.body) == ("Groceries", "milk")


def test_the_limits_are_inclusive() -> None:
    note = NoteIn(title="t" * 200, body="b" * 10_000)

    assert len(note.title) == 200
    assert len(note.body) == 10_000


@pytest.mark.parametrize(
    "fields",
    [
        {"title": ""},
        {"title": "   "},
        {"title": "t" * 201},
        {"title": "ok", "body": "b" * 10_001},
        {"title": "ok", "body": None},
        {"body": "no title"},
    ],
)
def test_text_outside_the_limits_is_refused(fields: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        NoteIn.model_validate(fields)


@pytest.mark.parametrize("field", ["owner", "id", "created_at"])
def test_a_client_cant_set_fields_the_server_owns(field: str) -> None:
    with pytest.raises(ValidationError):
        NoteIn.model_validate({"title": "ok", field: "someone-else"})
