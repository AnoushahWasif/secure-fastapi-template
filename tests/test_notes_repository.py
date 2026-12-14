import base64
import uuid

import boto3
import pytest
from botocore.exceptions import ClientError

from app.notes.models import NoteIn
from app.notes.repository import MAX_PAGE_SIZE, InvalidPageTokenError, NotesRepository
from app.notes.storage import notes_table
from app.settings import Settings

ALICE, BOB = "alice-sub", "bob-sub"


def _token(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def test_a_created_note_comes_back_for_its_owner(notes: NotesRepository) -> None:
    created = notes.create(ALICE, NoteIn(title="Groceries", body="milk"))

    assert notes.get(ALICE, created.id) == created


def test_someone_elses_note_looks_exactly_like_a_missing_one(notes: NotesRepository) -> None:
    note = notes.create(ALICE, NoteIn(title="Private"))

    assert notes.get(BOB, note.id) is None
    assert notes.delete(BOB, note.id) is False
    assert notes.get(ALICE, note.id) == note


def test_a_deleted_note_is_gone_and_deleting_again_says_so(notes: NotesRepository) -> None:
    note = notes.create(ALICE, NoteIn(title="Temporary"))

    assert notes.delete(ALICE, note.id) is True
    assert notes.get(ALICE, note.id) is None
    assert notes.delete(ALICE, note.id) is False


@pytest.mark.parametrize("note_id", ["", "../other", str(uuid.uuid4()), "x" * 2000])
def test_an_id_that_isnt_a_note_id_never_reaches_dynamodb(notes: NotesRepository, note_id: str) -> None:
    assert notes.get(ALICE, note_id) is None
    assert notes.delete(ALICE, note_id) is False


def test_a_page_lists_only_the_callers_notes_newest_first(notes: NotesRepository) -> None:
    first = notes.create(ALICE, NoteIn(title="first"))
    notes.create(BOB, NoteIn(title="bob's"))
    second = notes.create(ALICE, NoteIn(title="second"))

    page = notes.page(ALICE)

    assert [n.id for n in page.items] == [second.id, first.id]
    assert page.next_token is None


def test_paging_returns_every_note_once_in_order(notes: NotesRepository) -> None:
    made = [notes.create(ALICE, NoteIn(title=f"note {i}")).id for i in range(5)]

    seen: list[str] = []
    token: str | None = None
    while True:
        page = notes.page(ALICE, limit=2, page_token=token)
        seen += [n.id for n in page.items]
        token = page.next_token
        if token is None:
            break

    assert seen == list(reversed(made))


def test_a_token_passed_to_someone_else_only_pages_their_own_notes(notes: NotesRepository) -> None:
    for i in range(3):
        notes.create(ALICE, NoteIn(title=f"alice {i}"))
    bobs = notes.create(BOB, NoteIn(title="bob's only note"))
    alices_token = notes.page(ALICE, limit=1).next_token

    page = notes.page(BOB, page_token=alices_token)

    assert all(n.id == bobs.id for n in page.items)


@pytest.mark.parametrize("token", ["!!!", _token("hello"), _token(str(uuid.uuid4())), "\udcff"])
def test_a_token_that_isnt_ours_is_refused(notes: NotesRepository, token: str) -> None:
    with pytest.raises(InvalidPageTokenError):
        notes.page(ALICE, page_token=token)


@pytest.mark.parametrize("limit", [0, -1, MAX_PAGE_SIZE + 1])
def test_a_page_size_outside_1_to_50_is_refused(notes: NotesRepository, limit: int) -> None:
    with pytest.raises(ValueError, match="limit"):
        notes.page(ALICE, limit=limit)


@pytest.mark.parametrize("owner", ["", "x" * 256])
def test_an_empty_or_oversized_owner_is_refused(notes: NotesRepository, owner: str) -> None:
    with pytest.raises(ValueError, match="owner"):
        notes.create(owner, NoteIn(title="no one's"))


def test_other_dynamodb_errors_are_not_hidden(aws: None) -> None:
    missing = NotesRepository(boto3.resource("dynamodb").Table("no-such-table"))

    with pytest.raises(ClientError):
        missing.delete(ALICE, "0193b8a2-1c3d-7e4f-8a5b-6c7d8e9f0a1b")


def test_the_table_comes_from_settings(aws: None) -> None:
    table = notes_table(Settings(table_name="team-notes", dynamodb_endpoint_url="http://localhost:8001"))

    assert table.name == "team-notes"
    assert table.meta.client.meta.endpoint_url == "http://localhost:8001/"
