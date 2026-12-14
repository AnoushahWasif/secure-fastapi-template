import base64
import binascii
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from app.notes.ids import is_note_id, new_note_id
from app.notes.models import Note, NoteIn

if TYPE_CHECKING:
    from mypy_boto3_dynamodb.service_resource import Table

MAX_PAGE_SIZE = 50
DEFAULT_PAGE_SIZE = 20


class InvalidPageTokenError(ValueError):
    pass


@dataclass(frozen=True)
class Page:
    items: list[Note]
    next_token: str | None


class NotesRepository:
    """Every method takes the owner and works inside that owner's key, so another user's note can't
    come back however its id was learned (THREAT_MODEL T1). Unknown and someone else's look the same."""

    def __init__(self, table: "Table") -> None:
        self._table = table

    def create(self, owner: str, note: NoteIn) -> Note:
        created = Note(id=new_note_id(), title=note.title, body=note.body, created_at=datetime.now(UTC))
        self._table.put_item(
            Item={
                "owner": _owner(owner),
                "note_id": created.id,
                "title": created.title,
                "body": created.body,
                "created_at": created.created_at.isoformat(),
            },
            ConditionExpression="attribute_not_exists(note_id)",
        )
        return created

    def get(self, owner: str, note_id: str) -> Note | None:
        if not is_note_id(note_id):
            return None
        item = self._table.get_item(Key={"owner": _owner(owner), "note_id": note_id}, ConsistentRead=True).get("Item")
        return _note(item) if item else None

    def delete(self, owner: str, note_id: str) -> bool:
        if not is_note_id(note_id):
            return False
        try:
            self._table.delete_item(
                Key={"owner": _owner(owner), "note_id": note_id},
                ConditionExpression="attribute_exists(note_id)",
            )
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                return False
            raise
        return True

    def page(self, owner: str, limit: int = DEFAULT_PAGE_SIZE, page_token: str | None = None) -> Page:
        """Newest first. The token holds only a note id; the owner is always the caller's, so a token
        passed to someone else just starts a page in their own notes (THREAT_MODEL I3)."""
        if not 1 <= limit <= MAX_PAGE_SIZE:
            raise ValueError(f"limit must be 1 to {MAX_PAGE_SIZE}")
        query: dict[str, Any] = {
            "KeyConditionExpression": Key("owner").eq(_owner(owner)),
            "ScanIndexForward": False,
            "Limit": limit,
        }
        if page_token is not None:
            query["ExclusiveStartKey"] = {"owner": owner, "note_id": _decode(page_token)}
        result = self._table.query(**query)
        last = result.get("LastEvaluatedKey")
        return Page(
            items=[_note(item) for item in result.get("Items", [])],
            next_token=_encode(str(last["note_id"])) if last else None,
        )


def _owner(owner: str) -> str:
    # The token's subject. An empty one would put every caller without a subject into one shared space.
    if not owner or len(owner) > 255:
        raise ValueError("owner must be 1 to 255 characters")
    return owner


def _note(item: dict[str, Any]) -> Note:
    return Note(
        id=str(item["note_id"]),
        title=str(item["title"]),
        body=str(item["body"]),
        created_at=datetime.fromisoformat(str(item["created_at"])),
    )


def _encode(note_id: str) -> str:
    return base64.urlsafe_b64encode(note_id.encode()).decode().rstrip("=")


def _decode(token: str) -> str:
    try:
        note_id = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode()
    except (binascii.Error, UnicodeDecodeError, ValueError) as error:
        raise InvalidPageTokenError from error
    if not is_note_id(note_id):
        raise InvalidPageTokenError
    return note_id
