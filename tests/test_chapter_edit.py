"""draft 章节修正的 HTTP 契约、正文完整性、归属和事务回滚。"""

from __future__ import annotations

import sqlite3

import pytest

from _ingest_helpers import client
from server import schemas as S
from server.api import current_user
from server.store import ChapterConflict, NotFound

CHAPTERS = [("第一章", "甲乙 丙丁\n😀戊己"), ("第二章", "庚辛壬癸"), ("第三章", "天地玄黄")]
OPERATIONS = [
    ("patch", "", {"title": "修改标题"}),
    ("post", "/merge", None),
    ("post", "/split", {"offset": 2}),
    ("delete", "", None),
]


@pytest.fixture
def book_id(client):
    return client.app.state.store.create_book("local", "修正测试", CHAPTERS)


def chapter(client, book_id, n):
    response = client.get(f"/api/books/{book_id}/chapters/{n}")
    assert response.status_code == 200
    return response.json()


def snapshot(client, book_id):
    store = client.app.state.store
    return store.get_book("local", book_id).model_dump(), store.chapters_raw(book_id)


def assert_counts(client, book_id, expected):
    board = client.get(f"/api/books/{book_id}/board").json()
    assert [c["index"] for c in board["chapters"]] == list(range(1, len(expected) + 1))
    assert [c["title"] for c in board["chapters"]] == [title for title, _ in expected]
    assert board["book"]["chapter_count"] == len(expected)
    assert board["book"]["word_count"] == sum(len("".join(text.split())) for _, text in expected)
    for i, (title, content) in enumerate(expected, 1):
        result = chapter(client, book_id, i)
        assert result["content"] == content
        assert result["title"] == title
        assert result["words"] == len("".join(content.split()))
    assert client.get(f"/api/books/{book_id}/chapters/{len(expected) + 1}").status_code == 404


def test_patch_title(client, book_id):
    response = client.patch(f"/api/books/{book_id}/chapters/1", json={"title": "  新标题  "})
    assert response.status_code == 200
    assert response.json()["status"] == "draft"
    assert response.json()["chapter_count"] == 3
    assert_counts(client, book_id, [("新标题", CHAPTERS[0][1]), *CHAPTERS[1:]])


def test_merge_with_next(client, book_id):
    response = client.post(f"/api/books/{book_id}/chapters/1/merge")
    assert response.status_code == 200
    assert response.json()["chapter_count"] == 2
    assert_counts(client, book_id, [(CHAPTERS[0][0], CHAPTERS[0][1] + "\n\n" + CHAPTERS[1][1]), CHAPTERS[2]])


@pytest.mark.parametrize("title", [None, "新分章"])
def test_split_preserves_every_character(client, book_id, title):
    content = CHAPTERS[0][1]
    offset = content.index("😀") + 1
    body = {"offset": offset}
    if title is not None:
        body["title"] = title
    response = client.post(f"/api/books/{book_id}/chapters/1/split", json=body)
    assert response.status_code == 200
    assert response.json()["chapter_count"] == 4
    assert_counts(client, book_id, [("第一章", content[:offset]),
                                    (title or "第一章（续）", content[offset:]), *CHAPTERS[1:]])
    assert chapter(client, book_id, 1)["content"] + chapter(client, book_id, 2)["content"] == content


def test_delete_reindexes_and_can_delete_last(client, book_id):
    response = client.delete(f"/api/books/{book_id}/chapters/2")
    assert response.status_code == 200
    assert response.json()["chapter_count"] == 2
    assert_counts(client, book_id, [CHAPTERS[0], CHAPTERS[2]])
    for _ in range(2):
        assert client.delete(f"/api/books/{book_id}/chapters/1").status_code == 200
    assert_counts(client, book_id, [])
    assert client.get(f"/api/books/{book_id}").json()["word_count"] == 0


@pytest.mark.parametrize("method,suffix,body", OPERATIONS)
@pytest.mark.parametrize("status", ["queued", "analyzing", "ready", "failed"])
def test_only_draft_is_editable(client, book_id, method, suffix, body, status):
    store = client.app.state.store
    store.set_book_status(book_id, status)
    before = snapshot(client, book_id)
    response = client.request(method, f"/api/books/{book_id}/chapters/1{suffix}", json=body)
    assert response.status_code == 409
    assert response.json()["detail"] == "只能在开始拆解前修正分章。"
    assert snapshot(client, book_id) == before


@pytest.mark.parametrize("method,suffix,body", OPERATIONS)
@pytest.mark.parametrize("target", ["missing-book", "missing-chapter", "other-owner"])
def test_not_found_and_owner_isolation(client, book_id, method, suffix, body, target):
    before = snapshot(client, book_id)
    path_book, index = ("missing", 1) if target == "missing-book" else (book_id, 999 if target == "missing-chapter" else 1)
    if target == "other-owner":
        client.app.dependency_overrides[current_user] = lambda: "other"
    response = client.request(method, f"/api/books/{path_book}/chapters/{index}{suffix}", json=body)
    assert response.status_code == 404
    assert "没有找到" in response.json()["detail"]
    client.app.dependency_overrides.clear()
    assert snapshot(client, book_id) == before


@pytest.mark.parametrize("method,suffix,body", OPERATIONS)
@pytest.mark.parametrize("index", ["invalid", "0", "-1"])
def test_invalid_index_422(client, book_id, method, suffix, body, index):
    before = snapshot(client, book_id)
    response = client.request(method, f"/api/books/{book_id}/chapters/{index}{suffix}", json=body)
    assert response.status_code == 422
    assert snapshot(client, book_id) == before


@pytest.mark.parametrize("body", [{}, {"title": ""}, {"title": " \t"}, {"title": None},
                                   {"title": "字" * 201}, {"title": "甲\n乙"}, {"title": 12}])
def test_bad_title_422(client, book_id, body):
    before = snapshot(client, book_id)
    response = client.patch(f"/api/books/{book_id}/chapters/1", json=body)
    assert response.status_code == 422
    assert snapshot(client, book_id) == before


@pytest.mark.parametrize("body", [
    {}, {"offset": 0}, {"offset": -1}, {"offset": 9999}, {"offset": True}, {"offset": 1.5},
    {"offset": "2"}, {"offset": None}, {"offset": len(CHAPTERS[0][1])},
    {"offset": 2, "title": ""}, {"offset": 2, "title": "字" * 201}, {"offset": 2, "title": "甲\n乙"},
])
def test_bad_split_422(client, book_id, body):
    before = snapshot(client, book_id)
    response = client.post(f"/api/books/{book_id}/chapters/1/split", json=body)
    assert response.status_code == 422
    assert snapshot(client, book_id) == before


def test_split_does_not_make_blank_chapter(client):
    store = client.app.state.store
    book_id = store.create_book("local", "空白测试", [("章", "  正文  ")])
    for offset in (1, 5):
        before = snapshot(client, book_id)
        response = client.post(f"/api/books/{book_id}/chapters/1/split", json={"offset": offset})
        assert response.status_code == 422
        assert "正文" in response.json()["detail"]
        assert snapshot(client, book_id) == before


def test_merge_last_is_422(client, book_id):
    before = snapshot(client, book_id)
    response = client.post(f"/api/books/{book_id}/chapters/3/merge")
    assert response.status_code == 422
    assert "下一章" in response.json()["detail"]
    assert snapshot(client, book_id) == before


@pytest.mark.parametrize("action", ["title", "merge", "split", "delete"])
def test_transaction_rolls_back_all_rows_and_counts(client, book_id, action):
    store = client.app.state.store
    before = snapshot(client, book_id)
    with store._db() as db:
        db.execute("CREATE TRIGGER fail_chapter_write BEFORE INSERT ON chapters "
                   "BEGIN SELECT RAISE(ABORT, 'test rollback'); END")
    with pytest.raises(sqlite3.IntegrityError, match="test rollback"):
        store._edit_chapters("local", book_id, 1, action, title="新标题", offset=2)
    assert snapshot(client, book_id) == before


def test_store_enforces_status_and_owner_without_http(client, book_id):
    store = client.app.state.store
    with pytest.raises(NotFound):
        store.delete_chapter("other", book_id, 1)
    store.enqueue_job("local", book_id)
    for operation in [lambda: store.patch_chapter("local", book_id, 1, "标题"),
                      lambda: store.merge_chapter("local", book_id, 1),
                      lambda: store.split_chapter("local", book_id, 1, 2),
                      lambda: store.delete_chapter("local", book_id, 1)]:
        with pytest.raises(ChapterConflict):
            operation()


def test_user_cards_preserved_and_cancelled_extraction_invalidated(client, book_id):
    store = client.app.state.store
    manual = store.create_card("local", book_id, S.Character(name="手建", origin="user", user_edited=True))
    edited = store.create_card("local", book_id, S.Character(name="手改", origin="ai", user_edited=True))
    store.save_extraction(book_id, 1, {"summary": "旧缓存"})
    store.enqueue_job("local", book_id)
    store.cancel_job("local", book_id)
    # 有卡片时取消会回到 ready，此处单独模拟恢复为 draft 的已有缓存数据。
    store.set_book_status(book_id, "draft")
    response = client.post(f"/api/books/{book_id}/chapters/1/merge")
    assert response.status_code == 200
    assert all(row["extraction"] is None and row["digest"] == "{}" for row in store.chapters_raw(book_id))
    assert store.board("local", book_id).characters == [manual, edited]
