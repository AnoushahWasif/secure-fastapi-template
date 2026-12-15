import threading
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel
from starlette.exceptions import HTTPException

from app.auth import Principal, Scope
from app.notes.models import Note, NoteIn
from app.notes.repository import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE, InvalidPageTokenError, NotesRepository
from app.notes.storage import notes_table
from app.settings import Settings

router = APIRouter(prefix="/v1/notes", tags=["notes"])


class PerThreadRepository:
    """boto3 resources aren't thread-safe and sync routes run on a thread pool, so each thread gets its own."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._local = threading.local()

    def __call__(self) -> NotesRepository:
        repository: NotesRepository | None = getattr(self._local, "notes", None)
        if repository is None:
            repository = self._local.notes = NotesRepository(notes_table(self._settings))
        return repository


def notes_repository(request: Request) -> NotesRepository:
    per_thread: PerThreadRepository = request.app.state.notes
    return per_thread()


Reader = Annotated[Principal, Depends(Scope("notes/read"))]
Writer = Annotated[Principal, Depends(Scope("notes/write"))]
Notes = Annotated[NotesRepository, Depends(notes_repository)]

NOT_FOUND = "The note doesn't exist"


class NotePage(BaseModel):
    items: list[Note]
    next_token: str | None


@router.post("", status_code=201)
def create_note(note: NoteIn, user: Writer, notes: Notes, response: Response) -> Note:
    created = notes.create(user.subject, note)
    response.headers["Location"] = f"{router.prefix}/{created.id}"
    return created


@router.get("")
def list_notes(
    user: Reader,
    notes: Notes,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
    page_token: Annotated[str | None, Query(max_length=64)] = None,
) -> NotePage:
    try:
        page = notes.page(user.subject, limit, page_token)
    except InvalidPageTokenError:
        raise HTTPException(400, "The page token isn't valid") from None
    return NotePage(items=page.items, next_token=page.next_token)


# Someone else's note gets the same 404 as a missing one. A 403 would confirm the id exists (THREAT_MODEL T1).
@router.get("/{note_id}")
def get_note(note_id: str, user: Reader, notes: Notes) -> Note:
    note = notes.get(user.subject, note_id)
    if note is None:
        raise HTTPException(404, NOT_FOUND)
    return note


@router.delete("/{note_id}", status_code=204)
def delete_note(note_id: str, user: Writer, notes: Notes) -> None:
    if not notes.delete(user.subject, note_id):
        raise HTTPException(404, NOT_FOUND)
