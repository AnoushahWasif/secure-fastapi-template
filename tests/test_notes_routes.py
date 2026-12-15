from typing import Any

import boto3
import pytest
from fastapi.testclient import TestClient

from app.notes.storage import create_table
from tests.conftest import build_app
from tests.tokens import mint

ALICE = {"Authorization": f"Bearer {mint(sub='alice-sub')}"}
BOB = {"Authorization": f"Bearer {mint(sub='bob-sub')}"}
READ_ONLY = {"Authorization": f"Bearer {mint(sub='alice-sub', scope='notes:read')}"}
WRITE_ONLY = {"Authorization": f"Bearer {mint(sub='alice-sub', scope='notes:write')}"}


def _create(api: TestClient, title: str = "Groceries", headers: dict[str, str] = ALICE) -> dict[str, Any]:
    response = api.post("/v1/notes", json={"title": title, "body": "milk"}, headers=headers)
    assert response.status_code == 201
    note: dict[str, Any] = response.json()
    return note


def test_a_created_note_can_be_read_back(api: TestClient) -> None:
    response = api.post("/v1/notes", json={"title": "  Groceries ", "body": "milk"}, headers=ALICE)

    assert response.status_code == 201
    note = response.json()
    assert response.headers["location"] == f"/v1/notes/{note['id']}"
    assert (note["title"], note["body"]) == ("Groceries", "milk")
    assert api.get(response.headers["location"], headers=ALICE).json() == note


def test_the_owner_comes_from_the_token_never_the_body(api: TestClient) -> None:
    response = api.post("/v1/notes", json={"title": "x", "owner": "bob-sub", "id": "chosen"}, headers=ALICE)

    assert response.status_code == 422
    assert {e["field"] for e in response.json()["errors"]} == {"body.owner", "body.id"}


def test_a_deleted_note_is_gone(api: TestClient) -> None:
    note = _create(api)

    assert api.delete(f"/v1/notes/{note['id']}", headers=ALICE).status_code == 204
    assert api.get(f"/v1/notes/{note['id']}", headers=ALICE).status_code == 404
    assert api.delete(f"/v1/notes/{note['id']}", headers=ALICE).status_code == 404


@pytest.mark.parametrize("note_id", ["0193b8a2-1c3d-7e4f-8a5b-6c7d8e9f0a1b", "not-an-id", "x" * 300])
def test_a_missing_note_is_a_404_problem(api: TestClient, note_id: str) -> None:
    response = api.get(f"/v1/notes/{note_id}", headers=ALICE)

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["title"] == "The note doesn't exist"


def test_every_route_treats_another_users_note_as_missing(api: TestClient) -> None:
    note = _create(api, "Alice's private note")
    path = f"/v1/notes/{note['id']}"
    missing = api.get("/v1/notes/0193b8a2-1c3d-7e4f-8a5b-6c7d8e9f0a1b", headers=BOB)

    by_bob = [api.get(path, headers=BOB), api.delete(path, headers=BOB)]

    assert [r.status_code for r in by_bob] == [404, 404]
    assert all(r.json()["title"] == missing.json()["title"] for r in by_bob)
    assert api.get("/v1/notes", headers=BOB).json() == {"items": [], "next_token": None}
    assert api.get(path, headers=ALICE).json() == note


def test_paging_through_the_api_returns_every_note_once_newest_first(api: TestClient) -> None:
    made = [_create(api, f"note {i}")["id"] for i in range(5)]

    seen: list[str] = []
    params: dict[str, Any] = {"limit": 2}
    while True:
        page = api.get("/v1/notes", params=params, headers=ALICE).json()
        seen += [n["id"] for n in page["items"]]
        if page["next_token"] is None:
            break
        params["page_token"] = page["next_token"]

    assert seen == list(reversed(made))


@pytest.mark.parametrize("limit", [0, 51, -1, "ten"])
def test_a_page_size_outside_1_to_50_is_a_validation_problem(api: TestClient, limit: int | str) -> None:
    response = api.get("/v1/notes", params={"limit": limit}, headers=ALICE)

    assert response.status_code == 422
    assert response.json()["errors"][0]["field"] == "query.limit"


@pytest.mark.parametrize("token", ["!!!", "aGVsbG8", "x" * 65])
def test_a_page_token_we_didnt_issue_is_refused(api: TestClient, token: str) -> None:
    response = api.get("/v1/notes", params={"page_token": token}, headers=ALICE)

    assert response.status_code in (400, 422)
    assert token not in response.text


def test_a_tampered_page_token_is_a_400(api: TestClient) -> None:
    response = api.get("/v1/notes", params={"page_token": "aGVsbG8"}, headers=ALICE)

    assert response.status_code == 400
    assert response.json()["title"] == "The page token isn't valid"


ROUTES = [
    ("post", "/v1/notes", {"title": "x"}),
    ("get", "/v1/notes", None),
    ("get", "/v1/notes/0193b8a2-1c3d-7e4f-8a5b-6c7d8e9f0a1b", None),
    ("delete", "/v1/notes/0193b8a2-1c3d-7e4f-8a5b-6c7d8e9f0a1b", None),
]


@pytest.mark.parametrize(("method", "path", "body"), ROUTES)
def test_every_notes_route_needs_a_token_even_before_the_body_is_checked(
    api: TestClient, method: str, path: str, body: object
) -> None:
    # A body that fails validation too: without a token, the answer must still be 401, not a 422 that
    # describes the API to a stranger.
    response = api.request(method, path, json={"bogus": True} if body else None)

    assert response.status_code == 401


@pytest.mark.parametrize(
    ("method", "path", "body", "headers"),
    [
        ("post", "/v1/notes", {"title": "x"}, READ_ONLY),
        ("delete", "/v1/notes/0193b8a2-1c3d-7e4f-8a5b-6c7d8e9f0a1b", None, READ_ONLY),
        ("get", "/v1/notes", None, WRITE_ONLY),
        ("get", "/v1/notes/0193b8a2-1c3d-7e4f-8a5b-6c7d8e9f0a1b", None, WRITE_ONLY),
    ],
)
def test_each_route_needs_its_own_scope(
    api: TestClient, method: str, path: str, body: object, headers: dict[str, str]
) -> None:
    assert api.request(method, path, json=body, headers=headers).status_code == 403


def test_without_an_override_the_app_uses_the_table_from_settings(aws: None) -> None:
    create_table(boto3.resource("dynamodb"), "notes")

    with TestClient(build_app()) as client:
        created = client.post("/v1/notes", json={"title": "real table"}, headers=ALICE)
        listed = client.get("/v1/notes", headers=ALICE)

    assert created.status_code == 201
    assert [n["id"] for n in listed.json()["items"]] == [created.json()["id"]]
