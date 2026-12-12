from tests.conftest import PASSWORD, register


def test_first_user_registers_and_becomes_owner(client):
    s = register(client)
    assert s["role"] == "owner"
    me = client.get("/api/auth/me").json()
    assert me["user"]["email"] == "lead@example.com"


def test_registration_closed_after_first_user(client):
    register(client)
    r = client.post("/api/auth/register", json={
        "email": "other@example.com", "password": PASSWORD, "full_name": "X", "workspace_name": "Y"})
    assert r.status_code == 403
    assert client.get("/api/auth/registration-status").json()["open"] is False


def test_short_password_rejected(client):
    r = client.post("/api/auth/register", json={
        "email": "a@example.com", "password": "short", "full_name": "X", "workspace_name": "Y"})
    assert r.status_code == 422


def test_login_logout_and_wrong_password(client, owner):
    client.post("/api/auth/logout")
    assert client.get("/api/auth/me").status_code == 401
    assert client.post("/api/auth/login", json={"email": "lead@example.com", "password": "wrong-password!"}).status_code == 401
    r = client.post("/api/auth/login", json={"email": "LEAD@example.com", "password": PASSWORD})
    assert r.status_code == 200
    assert client.get("/api/auth/me").status_code == 200


def test_login_rate_limited(client, owner):
    for _ in range(10):
        client.post("/api/auth/login", json={"email": "lead@example.com", "password": "wrong-password!"})
    r = client.post("/api/auth/login", json={"email": "lead@example.com", "password": PASSWORD})
    assert r.status_code == 429


def test_csrf_header_required(client):
    r = client.post("/api/auth/login", json={"email": "x@example.com", "password": "x"},
                    headers={"x-requested-with": "nope"})
    assert r.status_code == 403


def test_tampered_cookie_rejected(client, owner):
    client.cookies.clear()
    client.cookies.set("sgos_session", "garbage")
    assert client.get("/api/auth/me").status_code == 401
