"""Every dashboard endpoint needs a login (the brief: no login = mark of zero)."""

import pytest

from conftest import PASSWORD, USERNAME, csrf_from, login

PROTECTED_GETS = ["/api/state", "/api/image", "/api/captures"]


@pytest.mark.parametrize("path", PROTECTED_GETS)
def test_api_needs_login(client, path):
    assert client.get(path).status_code == 401


def test_dashboard_redirects_to_login(client):
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login"


def test_api_docs_are_turned_off(client):
    for path in ["/docs", "/redoc", "/openapi.json"]:
        assert client.get(path).status_code == 404


def test_login_works_and_opens_dashboard(client):
    assert login(client).status_code == 303
    assert client.get("/api/state").status_code == 200
    assert client.get("/").status_code == 200


def test_wrong_password_fails(client):
    assert login(client, password="not the password").status_code == 401
    assert client.get("/api/state").status_code == 401


def test_unknown_user_gets_same_message(client):
    wrong_user = login(client, username="nobody")
    wrong_pass = login(client, password="not the password")
    assert wrong_user.status_code == wrong_pass.status_code == 401
    assert "Wrong username or password" in wrong_user.text
    assert "Wrong username or password" in wrong_pass.text


def test_login_without_csrf_token_is_refused(client):
    client.get("/login")
    response = client.post("/login", data={"username": USERNAME, "password": PASSWORD})
    assert response.status_code == 400
    assert client.get("/api/state").status_code == 401


def test_lockout_after_too_many_failures(client):
    for _ in range(5):
        assert login(client, password="not the password").status_code == 401
    # Even the right password is refused while locked out.
    assert login(client).status_code == 429


def test_lockout_expires(app, client):
    clock = [0.0]
    app.state.limiter.clock = lambda: clock[0]
    for _ in range(5):
        login(client, password="not the password")
    assert login(client).status_code == 429
    clock[0] += 301
    assert login(client).status_code == 303


def test_logout_needs_post_with_csrf(logged_in):
    assert logged_in.get("/logout").status_code == 405
    assert logged_in.post("/logout", data={"csrf_token": "forged"}).status_code == 400
    token = csrf_from(logged_in.get("/").text)
    assert logged_in.post("/logout", data={"csrf_token": token}, follow_redirects=False).status_code == 303
    assert logged_in.get("/api/state").status_code == 401


def test_deleted_user_loses_access(app, logged_in):
    with app.state.db.cursor() as cur:
        cur.execute("DELETE FROM users WHERE username = ?", (USERNAME,))
    assert logged_in.get("/api/state").status_code == 401


def test_security_headers_present(client):
    headers = client.get("/login").headers
    assert "script-src 'self'" in headers["content-security-policy"]
    assert headers["x-frame-options"] == "DENY"
    assert headers["x-content-type-options"] == "nosniff"


def test_one_ip_cannot_get_round_the_lockout_with_new_usernames(app, client):
    # 5 tries per username, but at most 20 failures per IP across all names.
    for i in range(20):
        assert login(client, username=f"guess{i}", password="nope").status_code == 401
    assert login(client, username="another", password="nope").status_code == 429
    assert login(client).status_code == 429  # even the right password waits it out
