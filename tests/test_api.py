import pytest

from conftest import run_pending
from server import schemas as S
from server.demo import seed_demo


def test_runtime_and_empty_shelf(client):
    assert client.get("/api/runtime").json() == {"provider": "fake", "model": "offline-test", "ready": True, "auth_mode": "local"}
    assert client.get("/api/books").json() == []


def test_runtime_without_model(client, app):
    app.state.llm = None
    assert client.get("/api/runtime").json() == {"provider": "unavailable", "model": "", "ready": False, "auth_mode": "local"}


def test_import_review_analyze_board_flow(client, app, fake_llm):
    text = "第一章 相遇\n林舟走过旧桥，小雨递来铜钥匙。\n第二章 开门\n小雨递来铜钥匙，林舟走过旧桥。"
    response = client.post("/api/books", data={"text": text, "title": "旧桥", "author": "作者", "source_kind": "own"})
    assert response.status_code == 201
    book = S.Book.model_validate(response.json())
    assert (book.status, book.chapter_count, book.source_kind, book.author) == ("draft", 2, "own", "作者")
    url = f"/api/books/{book.id}"
    # warnings 只在导入响应里填写，之后读取为 None
    stored = {**book.model_dump(), "warnings": None}
    assert client.get(url).json() == stored
    assert client.get("/api/books").json() == [stored]
    board = client.get(url + "/board")
    assert board.status_code == 200
    assert [c["title"] for c in board.json()["chapters"]] == ["第一章 相遇", "第二章 开门"]
    assert fake_llm.calls == []
    chapter = client.get(url + "/chapters/1")
    assert chapter.status_code == 200
    assert chapter.json()["content"] == "林舟走过旧桥，小雨递来铜钥匙。"
    assert client.patch(url, json={"title": "桥上", "overview": {"logline": "核对笔记"}}).status_code == 200
    assert client.get(url).json()["logline"] == "核对笔记"
    job = client.post(url + "/analyze")
    assert job.status_code == 200 and job.json()["status"] == "queued"
    assert client.post(url + "/analyze").json()["id"] == job.json()["id"]
    assert run_pending(app).status == "ready"
    final = client.get(url + "/board")
    assert final.status_code == 200
    board = S.Board.model_validate(final.json())
    assert board.book.title == "桥上" and board.book.job.status == "done"
    assert {c.name for c in board.characters} == {"林舟", "小雨"}
    assert len(board.events) == 2
    assert client.delete(url).status_code == 204
    assert client.get(url).status_code == 404


@pytest.mark.parametrize("filename,encoding", [("《旧桥》.txt", "gb18030"), ("旧桥.MD", "utf-8-sig")])
def test_file_import(client, filename, encoding):
    text = "第一章\n相遇。\n第二章\n开门。"
    response = client.post("/api/books", files={"file": (filename, text.encode(encoding), "text/plain")})
    assert response.status_code == 201
    assert (response.json()["title"], response.json()["chapter_count"]) == ("旧桥", 2)


def test_import_rejects_empty_or_unsupported(client):
    for kwargs in ({"data": {"text": " "}}, {"files": {"file": ("novel.pdf", b"pdf")}}):
        result = client.post("/api/books", **kwargs)
        assert result.status_code == 422
        assert isinstance(result.json()["detail"], str)
    assert client.get("/api/books").json() == []


def test_upload_uses_injected_limit(client, app):
    app.state.settings.max_upload_bytes = 8
    response = client.post("/api/books", files={"file": ("novel.txt", b"x" * 9)})
    assert response.status_code == 422
    assert client.get("/api/books").json() == []


@pytest.mark.parametrize("method,suffix,payload", [
    ("get", "", None), ("patch", "", {"title": "missing"}), ("delete", "", None),
    ("get", "/board", None), ("get", "/chapters/1", None), ("post", "/analyze", None),
    ("post", "/cancel", None), ("post", "/cards", {"kind": "character", "name": "林舟"}),
    ("patch", "/cards/missing", {"name": "林舟"}), ("delete", "/cards/missing", None),
])
def test_missing_book_returns_404(client, method, suffix, payload):
    kwargs = {"json": payload} if payload is not None else {}
    response = getattr(client, method)("/api/books/missing" + suffix, **kwargs)
    assert response.status_code == 404
    assert response.json()["detail"] == "没有找到这部作品或这张卡片。"


def test_missing_chapter_and_card(client, book_id):
    url = f"/api/books/{book_id}"
    assert client.get(url + "/chapters/999").status_code == 404
    assert client.patch(url + "/cards/missing", json={"name": "林舟"}).status_code == 404
    assert client.delete(url + "/cards/missing").status_code == 404


@pytest.mark.parametrize("suffix,payload", [("", {"source_kind": "invalid"}),
                                            ("/cards", {"kind": "unknown"}),
                                            ("/cards", {"kind": "character", "importance": 101})])
def test_invalid_request_returns_422(client, book_id, suffix, payload):
    method = client.post if suffix else client.patch
    assert method(f"/api/books/{book_id}" + suffix, json=payload).status_code == 422


def test_invalid_query_and_path_returns_422(client, book_id):
    url = f"/api/books/{book_id}"
    assert client.get(url + "/chapters/not-a-number").status_code == 422
    assert client.post(url + "/analyze?fresh=invalid").status_code == 422


@pytest.mark.parametrize("data,field,value", [
    ({"kind": "character", "name": "林舟"}, "summary", "用户笔记"),
    ({"kind": "relationship", "source": "a", "target": "b"}, "label", "朋友"),
    ({"kind": "plotline", "title": "寻钥"}, "summary", "用户笔记"),
    ({"kind": "event", "title": "相遇", "chapter": 1}, "summary", "用户笔记"),
    ({"kind": "foreshadowing", "title": "钥匙", "plant": {"chapter": 1, "detail": "交出"}}, "description", "笔记"),
    ({"kind": "setting", "name": "旧桥"}, "description", "用户笔记"),
])
def test_card_endpoints(client, book_id, data, field, value):
    url = f"/api/books/{book_id}/cards"
    response = client.post(url, json={**data, "id": "client-id", "origin": "ai", "user_edited": False})
    assert response.status_code == 201
    card = response.json()
    assert card["id"] != "client-id" and card["origin"] == "user" and card["user_edited"]
    response = client.patch(url + "/" + card["id"], json={field: value})
    assert response.status_code == 200 and response.json()[field] == value
    assert client.delete(url + "/" + card["id"]).status_code == 204


def test_invalid_card_patch_is_sanitized(client, book_id):
    url = f"/api/books/{book_id}/cards"
    card = client.post(url, json={"kind": "character", "name": "林舟"}).json()
    response = client.patch(url + "/" + card["id"], json={"importance": "PRIVATE novel content"})
    assert response.status_code == 422
    assert response.json() == {"detail": "卡片内容不符合格式要求。"}


def test_cancel_and_fresh_cache(client, app, book_id, fake_llm):
    url = f"/api/books/{book_id}"
    store = app.state.store
    store.save_extraction(book_id, 1, fake_llm.responses["extract"])
    client.post(url + "/analyze")
    client.post(url + "/analyze?fresh=true")
    assert store.chapters_raw(book_id)[0]["extraction"] is not None
    response = client.post(url + "/cancel")
    assert response.status_code == 200
    assert (response.json()["status"], response.json()["job"]["status"]) == ("draft", "cancelled")
    response = client.post(url + "/analyze?fresh=true")
    assert response.status_code == 200
    assert all(c["extraction"] is None for c in store.chapters_raw(book_id))


def test_demo_cannot_be_reanalyzed(client, app):
    seed_demo(app.state.store)
    book = client.get("/api/books").json()[0]
    assert book["is_demo"]
    response = client.post(f"/api/books/{book['id']}/analyze?fresh=true")
    assert response.status_code == 409
    assert response.json()["detail"] == "示例作品不附带正文，无法重新拆解。"
