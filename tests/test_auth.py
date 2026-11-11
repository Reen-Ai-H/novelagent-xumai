import pytest
from fastapi.testclient import TestClient

from conftest import config, create_app
from server.auth import COOKIE, TTL, RateLimiter, hash_password, token_hash, verify_password

PASSWORD = "test-password-only"
ORIGIN = {"Origin": "http://testserver"}


@pytest.fixture
def accounts(tmp_path, fake_llm):
    return create_app(config.Settings(_env_file=None, XUMAI_DATA_DIR=tmp_path,
                      XUMAI_AUTH_MODE="accounts", XUMAI_COOKIE_SECURE=False,
                      XUMAI_SEED_DEMO=False), llm=fake_llm, worker=False)


def register(client, email="reader@example.com"):
    result = client.post("/api/auth/register", json={"email": email, "password": PASSWORD})
    assert result.status_code == 201, result.text
    return result


def test_password_salt_and_verification():
    one, two = hash_password(PASSWORD), hash_password(PASSWORD)
    assert one != two and PASSWORD not in one
    assert verify_password(PASSWORD, one)
    assert not verify_password("wrong-password", one)


def test_session_lifecycle_and_sliding_expiry(accounts, monkeypatch, caplog):
    clock = [1000000]
    monkeypatch.setattr("server.auth.time.time", lambda: clock[0])
    with TestClient(accounts, headers=ORIGIN) as client:
        assert client.get("/api/auth/me").status_code == 401
        result = register(client, "  Reader@Example.COM ")
        user = result.json()
        assert user["email"] == "reader@example.com"
        assert set(user) == {"id", "email", "created_at"}
        cookie = result.headers["set-cookie"]
        assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Path=/" in cookie
        assert f"Max-Age={TTL}" in cookie
        token = client.cookies[COOKIE]
        store = accounts.state.store
        with store._db() as db:
            session = dict(db.execute("SELECT * FROM sessions").fetchone())
            stored_user = dict(db.execute("SELECT * FROM users").fetchone())
        assert session["token_hash"] == token_hash(token) and token not in str(session)
        assert PASSWORD not in str(stored_user)
        assert "password_hash" not in result.text and token not in result.text
        clock[0] += 100
        assert client.get("/api/auth/me").json() == user
        with store._db() as db:
            assert db.execute("SELECT expires_at FROM sessions").fetchone()[0] == clock[0] + TTL
        assert client.post("/api/auth/logout").status_code == 204
        client.cookies.set(COOKIE, token)
        assert client.get("/api/auth/me").status_code == 401
        client.cookies.clear()
        login = client.post("/api/auth/login", json={"email": user["email"], "password": PASSWORD})
        assert login.json() == user
        assert client.cookies[COOKIE] != token
        clock[0] += TTL
        assert client.get("/api/books").status_code == 401
        assert PASSWORD not in caplog.text and token not in caplog.text


def test_bad_login_duplicate_and_validation(accounts, caplog):
    with TestClient(accounts, headers=ORIGIN) as client:
        register(client)
        duplicate = client.post("/api/auth/register", json={"email": "READER@example.com", "password": PASSWORD})
        assert duplicate.status_code == 409
        failures = [client.post("/api/auth/login", json={"email": email, "password": "wrong-password"})
                    for email in ("reader@example.com", "unknown@example.com")]
        assert [r.status_code for r in failures] == [401, 401]
        assert failures[0].json() == failures[1].json() == {"detail": "邮箱或密码不正确。"}
        for payload in ({"email": "bad", "password": PASSWORD},
                        {"email": "new@example.com", "password": "short"},
                        {"email": "new@example.com", "password": {"secret": PASSWORD}}):
            response = client.post("/api/auth/register", json=payload)
            assert response.status_code == 422
            assert PASSWORD not in response.text and "short" not in response.text
        malformed = client.post("/api/auth/login", content='{"password":"private-secret",',
                                headers={"Content-Type": "application/json"})
        assert malformed.status_code == 422 and "private-secret" not in malformed.text
        assert PASSWORD not in caplog.text


def test_local_mode_stays_open(client):
    assert client.get("/api/auth/me").json() == {"id": "local", "email": "", "created_at": ""}
    for path in ("register", "login", "logout"):
        assert client.post("/api/auth/" + path, json={"email": "a@example.com", "password": PASSWORD}).status_code == 404
    assert client.get("/api/books").status_code == 200
    assert client.get("/api/runtime").json()["auth_mode"] == "local"


@pytest.mark.parametrize("headers", [
    {}, {"Origin": "null"}, {"Origin": "http://evil.example"},
    {"Origin": "https://testserver"}, {"Origin": "http://testserver:81"},
    {"Origin": "http://testserver.evil"}, {"Origin": "http://testserver:invalid"},
    {"Referer": "https://evil.example/page"},
    {"Origin": "null", "Referer": "http://testserver/page"},
])
def test_cross_site_rejected(accounts, headers):
    with TestClient(accounts) as client:
        for method, path in (("POST", "/api/auth/login"), ("POST", "/api/auth/logout"),
                             ("PATCH", "/api/books/other"), ("DELETE", "/api/books/other")):
            assert client.request(method, path, headers=headers).status_code == 403


def test_referer_and_secure_cookie(accounts):
    accounts.state.settings.cookie_secure = True
    with TestClient(accounts, base_url="https://testserver",
                    headers={"Referer": "https://testserver/login"}) as client:
        result = register(client)
        assert "Secure" in result.headers["set-cookie"]
        assert client.get("/api/auth/me").status_code == 200


def test_limits_by_ip_and_email(accounts, monkeypatch):
    with TestClient(accounts, headers=ORIGIN) as client:
        for i in range(10):
            assert client.post("/api/auth/login", json={"email": f"a{i}@example.com", "password": PASSWORD}).status_code == 401
        assert client.post("/api/auth/register", json={"email": "z@example.com", "password": PASSWORD}).status_code == 429
    accounts.state.auth_limiter = RateLimiter()
    for i in range(11):
        with TestClient(accounts, headers=ORIGIN, client=(f"192.0.2.{i}", 123)) as client:
            result = client.post("/api/auth/login", json={"email": "same@example.com", "password": PASSWORD})
            assert result.status_code == (401 if i < 10 else 429)
    timer = [0]
    monkeypatch.setattr("server.auth.time.monotonic", lambda: timer[0])
    limiter = RateLimiter(limit=1)
    assert limiter.allow("key") and not limiter.allow("key")
    timer[0] = 600
    assert limiter.allow("key")


BOOK_ROUTES = [
    ("GET", "", None), ("PATCH", "", {"title": "changed"}), ("DELETE", "", None),
    ("GET", "/board", None), ("GET", "/estimate", None),
    ("GET", "/export", None),
    ("POST", "/analyze", None), ("POST", "/cancel", None),
    ("GET", "/chapters/1", None), ("PATCH", "/chapters/1", {"title": "changed"}),
    ("POST", "/chapters/1/merge", None), ("POST", "/chapters/1/split", {"offset": 1}),
    ("DELETE", "/chapters/1", None), ("POST", "/cards", {"kind": "character", "name": "new"}),
    ("PATCH", "/cards/{card_id}", {"name": "changed"}), ("DELETE", "/cards/{card_id}", None),
]


def test_every_book_route_is_isolated(accounts):
    store = accounts.state.store
    legacy = store.create_book("local", "原本地作品", [("章", "正文")])
    with TestClient(accounts, headers=ORIGIN) as owner, TestClient(accounts, headers=ORIGIN) as other:
        owner_id = register(owner).json()["id"]
        register(other, "other@example.com")
        book = owner.post("/api/books", data={"text": "第一章\n甲乙丙。\n第二章\n丁戊己。"}).json()
        root = "/api/books/" + book["id"]
        card = owner.post(root + "/cards", json={"kind": "character", "name": "甲"}).json()
        owner.post(root + "/analyze")
        before = store.board(owner_id, book["id"]).model_dump()
        covered = set()
        for method, suffix, payload in BOOK_ROUTES:
            url = root + suffix.format(card_id=card["id"])
            result = other.request(method, url, **({"json": payload} if payload is not None else {}))
            assert result.status_code == 404, (method, suffix, result.text)
            covered.add((method, ("/api/books/{book_id}" + suffix).replace("/chapters/1", "/chapters/{index}")))
        # Fail when a new book endpoint is added without an isolation case.
        expected = {(method.upper(), path) for path, operations in accounts.openapi()["paths"].items()
                    if "{book_id}" in path for method in operations}
        assert covered == expected
        assert other.get("/api/books").json() == []
        assert other.get("/api/books/" + legacy).status_code == 404
        assert store.board(owner_id, book["id"]).model_dump() == before
        assert store.get_book("local", legacy).title == "原本地作品"


def test_anonymous_book_routes_require_login(accounts):
    with TestClient(accounts, headers=ORIGIN) as client:
        assert client.get("/api/books").status_code == 401
        assert client.post("/api/books", data={"text": "测试正文"}).status_code == 401
        for method, suffix, payload in BOOK_ROUTES:
            result = client.request(method, "/api/books/missing" + suffix.format(card_id="missing"),
                                    **({"json": payload} if payload is not None else {}))
            assert result.status_code == 401, (method, suffix)


def test_account_export_import_and_cookie_renewal(accounts):
    accounts.state.settings.seed_demo = True
    with TestClient(accounts, headers=ORIGIN) as owner, TestClient(accounts, headers=ORIGIN) as other:
        owner_id = register(owner).json()["id"]
        register(other, "other@example.com")
        book = owner.get("/api/books").json()[0]
        result = owner.get(f"/api/books/{book['id']}/export?format=json")
        assert result.status_code == 200
        assert f"Max-Age={TTL}" in result.headers["set-cookie"]
        imported = owner.post("/api/books/import-board", files={"file": ("backup.json", result.content)})
        assert imported.status_code == 201
        copied = imported.json()["id"]
        assert accounts.state.store.get_book(owner_id, copied).status == "ready"
        assert other.get(f"/api/books/{copied}/export").status_code == 404


def test_demo_is_per_account(accounts):
    accounts.state.settings.seed_demo = True
    with TestClient(accounts, headers=ORIGIN) as a, TestClient(accounts, headers=ORIGIN) as b:
        register(a)
        register(b, "other@example.com")
        books = [c.get("/api/books").json() for c in (a, b)]
        assert all(len(shelf) == 1 for shelf in books)
        assert books[0][0]["id"] != books[1][0]["id"]
        boards = [c.get(f"/api/books/{shelf[0]['id']}/board").json() for c, shelf in zip((a, b), books)]
        ids = [{card["id"] for card in board["characters"]} for board in boards]
        assert ids[0] and ids[1] and ids[0].isdisjoint(ids[1])
        for board, characters in zip(boards, ids):
            assert all({r["source"], r["target"]} <= characters for r in board["relationships"])
            assert all(set(ch["characters"]) <= characters for ch in board["chapters"])
        assert accounts.state.store.list_books("local") == []
