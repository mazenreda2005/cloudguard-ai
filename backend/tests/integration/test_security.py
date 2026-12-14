"""Access control, CSRF, throttling, limits and headers."""

from collections.abc import Callable

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.db import session_scope
from app.models import Role
from app.services import accounts

from .conftest import HEADERS, PASSWORD

API = "/api/v1"
ID = "00000000-0000-0000-0000-000000000001"
Login = Callable[[Role], TestClient]

# Least role that may call each route. "public" needs no session.
ACCESS = {
    "GET /health": "public", "POST /auth/login": "public", "POST /auth/logout": "public",
    "GET /auth/me": "viewer", "GET /overview": "viewer", "GET /projects": "viewer", "GET /projects/{project_id}": "viewer",
    "GET /projects/{project_id}/report": "viewer", "GET /snapshots/{snapshot_id}/files": "viewer",
    "GET /snapshots/{snapshot_id}/archive": "viewer", "GET /snapshots/{snapshot_id}/comparison": "viewer",
    "GET /scans": "viewer", "GET /scans/{scan_id}": "viewer", "GET /issues/{issue_id}": "viewer",
    "GET /remediations": "viewer", "GET /remediations/{remediation_id}": "viewer", "GET /evaluations": "viewer",
    "GET /evaluations/{run_id}": "viewer", "GET /audit": "viewer", "GET /system": "viewer",
    "POST /projects": "analyst", "POST /projects/{project_id}/scans": "analyst",
    "POST /projects/{project_id}/exports": "analyst", "POST /scans/{scan_id}/ai-review": "analyst",
    "POST /issues/{issue_id}/analyze": "analyst", "POST /remediations": "analyst", "POST /evaluations": "analyst",
    "POST /projects/{project_id}/apply": "reviewer", "POST /projects/{project_id}/revert": "reviewer",
    "POST /remediations/{remediation_id}/approve": "reviewer", "POST /remediations/{remediation_id}/reject": "reviewer",
    "GET /audit/verify": "reviewer",
    "GET /users": "admin", "POST /users": "admin", "PATCH /users/{user_id}": "admin",
}  # fmt: skip


def test_access_matrix_is_complete_and_enforced(app: object, login: Login) -> None:
    from app.api import auth, insights, issues, projects

    routes = [
        f"{method} {route.path}"
        for module in (auth, insights, issues, projects)
        for route in module.router.routes
        if isinstance(route, APIRoute)
        for method in route.methods
    ]
    assert sorted(routes) == sorted(ACCESS), "every route needs an entry in the access matrix"

    clients = {role: login(role) for role in Role}
    anonymous = TestClient(app, headers=HEADERS)  # type: ignore[arg-type]
    for route, least in ACCESS.items():
        if least == "public":
            continue
        method, path = route.split()
        url = API + path.replace("{project_id}", ID).replace("{snapshot_id}", ID).replace("{scan_id}", ID).replace(
            "{issue_id}", ID
        ).replace("{remediation_id}", ID).replace("{run_id}", ID).replace("{user_id}", ID)
        assert anonymous.request(method, url).status_code == 401, route
        for role, client in clients.items():
            status = client.request(method, url).status_code
            allowed = role.rank >= Role(least).rank
            assert (status != 403) is allowed, f"{route} as {role}: {status}"
            assert status < 500, f"{route} as {role}: {status}"


def test_state_changes_need_the_custom_header(app: object) -> None:
    client = TestClient(app)  # type: ignore[arg-type]
    response = client.post(f"{API}/auth/login", json={"email": "a@b.c", "password": "x"})
    assert response.status_code == 403
    assert client.options(f"{API}/auth/login", headers={"Origin": "https://evil.example"}).status_code == 405


def test_cookie_flags_and_logout(login: Login) -> None:
    client = login(Role.VIEWER)
    response = client.post(f"{API}/auth/login", json={"email": "viewer@example.com", "password": PASSWORD})
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=strict" in cookie
    token = client.cookies["cloudguard_session"]
    assert client.post(f"{API}/auth/logout").status_code == 204
    client.cookies.set("cloudguard_session", token, path="/api")
    assert client.get(f"{API}/auth/me").status_code == 401, "a logged-out token must not work again"


def test_login_throttling_survives_the_right_password(app: object, login: Login) -> None:
    login(Role.VIEWER)
    client = TestClient(app, headers=HEADERS)  # type: ignore[arg-type]
    body = {"email": "viewer@example.com", "password": "wrong"}
    assert [client.post(f"{API}/auth/login", json=body).status_code for _ in range(6)] == [401] * 5 + [429]
    assert client.post(f"{API}/auth/login", json=body | {"password": PASSWORD}).status_code == 429


def test_unknown_and_known_accounts_get_the_same_answer(app: object, login: Login) -> None:
    login(Role.VIEWER)
    client = TestClient(app, headers=HEADERS)  # type: ignore[arg-type]
    answers = [
        client.post(f"{API}/auth/login", json={"email": e, "password": "wrong"}).json()
        for e in ("viewer@example.com", "nobody@example.com")
    ]
    assert answers[0] == answers[1]


def test_deactivated_user_loses_access_at_once(login: Login) -> None:
    admin, viewer = login(Role.ADMIN), login(Role.VIEWER)
    user = next(u for u in admin.get(f"{API}/users").json() if u["role"] == "viewer")
    assert admin.patch(f"{API}/users/{user['id']}", json={"is_active": False}).status_code == 200
    assert viewer.get(f"{API}/auth/me").status_code == 401


def test_last_admin_cannot_be_removed(login: Login) -> None:
    admin = login(Role.ADMIN)
    me = admin.get(f"{API}/auth/me").json()
    assert admin.patch(f"{API}/users/{me['id']}", json={"role": "viewer"}).status_code == 409
    assert admin.patch(f"{API}/users/{me['id']}", json={"is_active": False}).status_code == 409


def test_user_rules(login: Login) -> None:
    admin = login(Role.ADMIN)
    new = {"email": "New@Example.com", "password": "long-enough-password", "role": "viewer"}
    created = admin.post(f"{API}/users", json=new)
    assert created.status_code == 201
    assert "password" not in created.text
    assert created.json()["email"] == "new@example.com"
    assert admin.post(f"{API}/users", json=new).status_code == 409
    assert admin.post(f"{API}/users", json=new | {"password": "short"}).status_code == 422


def test_size_limit_also_holds_without_a_length_header(login: Login) -> None:
    client = login(Role.ANALYST)
    big = b"x" * (7 * 1024 * 1024)
    files = [("files", ("a.tf", big))]
    assert client.post(f"{API}/projects", data={"name": "x"}, files=files).status_code == 413
    start = b'--x\r\nContent-Disposition: form-data; name="files"; filename="a.tf"\r\n\r\n'
    chunks = (part for part in (start, *(big[i : i + 65536] for i in range(0, len(big), 65536))))
    headers = {"Content-Type": "multipart/form-data; boundary=x"}
    assert client.post(f"{API}/projects", content=chunks, headers=headers).status_code == 413


@pytest.mark.parametrize("name", ["../../etc/cron.d/x.tf", "..\\x.tf", "/abs.tf"])
def test_path_traversal_upload(login: Login, name: str) -> None:
    response = login(Role.ANALYST).post(f"{API}/projects", data={"name": "x"}, files=[("files", (name, b"a = 1\n"))])
    assert response.status_code == 422


def test_security_headers(app: object) -> None:
    response = TestClient(app).get(f"{API}/health")  # type: ignore[arg-type]
    assert response.json() == {"status": "ok"}
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert "default-src 'none'" in response.headers["content-security-policy"]


def test_bootstrap_admin_only_runs_on_an_empty_system(db: None) -> None:
    from app.config import Settings

    settings = Settings(bootstrap_admin_email="Root@Example.com", bootstrap_admin_password="bootstrap-password")
    accounts.bootstrap_admin(settings)
    accounts.bootstrap_admin(Settings(bootstrap_admin_email="b@example.com", bootstrap_admin_password="other-password"))
    with session_scope() as session:
        assert accounts.active_admins(session) == 1
