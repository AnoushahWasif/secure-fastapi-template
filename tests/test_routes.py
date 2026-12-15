from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import iter_route_contexts

from app.auth import Scope
from app.main import create_app
from tests.conftest import build_app
from tests.tokens import settings_for

PUBLIC = {("GET", "/health"), ("GET", "/openapi.json"), ("HEAD", "/openapi.json")}


def _scopes(dependant: Dependant | None) -> set[str]:
    if dependant is None:
        return set()
    found = {d.call.scope for d in dependant.dependencies if isinstance(d.call, Scope)}
    for sub in dependant.dependencies:
        found |= _scopes(sub)
    return found


def _route_scopes(app: FastAPI) -> dict[tuple[str, str], set[str]]:
    # iter_route_contexts, not app.routes: since FastAPI 0.168 an included router is one entry in app.routes,
    # and its routes (with their prefixed paths) are only reachable through it. A plain Starlette route has
    # no dependant, so it counts as having no scope.
    return {
        (method, str(route.path)): _scopes(getattr(route, "dependant", None))
        for route in iter_route_contexts(app.routes)
        for method in route.methods or ()
    }


def _unprotected(app: FastAPI) -> set[tuple[str, str]]:
    return {key for key, scopes in _route_scopes(app).items() if not scopes and key not in PUBLIC}


def test_every_route_except_the_public_ones_declares_a_scope() -> None:
    # THREAT_MODEL E1: a new route without a Scope fails here, not in production.
    assert _unprotected(create_app(settings_for())) == set()


def test_the_inventory_catches_a_route_without_a_scope() -> None:
    unprotected = _unprotected(build_app())

    assert ("POST", "/_test/echo") in unprotected
    assert ("GET", "/_test/whoami") not in unprotected


def test_the_inventory_sees_every_route_with_the_scope_it_asks_for() -> None:
    # Also guards the two tests above against passing because they saw no routes at all.
    assert _route_scopes(create_app(settings_for())) == {
        ("GET", "/openapi.json"): set(),
        ("HEAD", "/openapi.json"): set(),
        ("GET", "/health"): set(),
        ("POST", "/v1/notes"): {"notes:write"},
        ("GET", "/v1/notes"): {"notes:read"},
        ("GET", "/v1/notes/{note_id}"): {"notes:read"},
        ("DELETE", "/v1/notes/{note_id}"): {"notes:write"},
    }
