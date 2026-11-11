import json
import re
import sqlite3
from copy import deepcopy
from urllib.parse import unquote

import pytest

from conftest import run_pending
from server import schemas as S
from server.api import current_user
from server.demo import seed_demo
from server.export import GROUPS, attachment, markdown


@pytest.fixture
def demo(client, app):
    seed_demo(app.state.store)
    return client.get("/api/books").json()[0]["id"]


def upload(client, payload):
    raw = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode()
    return client.post("/api/books/import-board", files={"file": ("backup.json", raw, "application/json")})


def normalized(board):
    result = deepcopy(board)
    mapping = {c["id"]: f"{group}:{i}" for group in GROUPS for i, c in enumerate(result[group])}
    for group in GROUPS:
        for c in result[group]:
            c["id"] = mapping[c["id"]]
            if group == "relationships":
                c["source"], c["target"] = mapping[c["source"]], mapping[c["target"]]
            for field in ("characters", "plotlines"):
                if field in c:
                    c[field] = [mapping[v] for v in c[field]]
    for c in result["chapters"]:
        c["characters"] = [mapping[v] for v in c["characters"]]
        c["pov"] = mapping.get(c["pov"], c["pov"])
    for key in ("id", "created_at", "updated_at", "is_demo", "job", "status", "warnings"):
        result["book"].pop(key)
    return result


def test_demo_downloads_are_readable_and_encoded(client, demo):
    board = client.get(f"/api/books/{demo}/board").json()
    for fmt in ("md", "json"):
        result = client.get(f"/api/books/{demo}/export?format={fmt}")
        assert result.status_code == 200
        assert result.headers["cache-control"] == "no-store"
        assert result.headers["x-content-type-options"] == "nosniff"
        disposition = result.headers["content-disposition"]
        assert f'filename="xumai-board.{fmt}"' in disposition
        assert unquote(disposition.split("filename*=UTF-8''")[1]) == board["book"]["title"] + "-拆解." + fmt
        if fmt == "json":
            data = result.json()
            assert data["format"] == "xumai-board" and data["version"] == 1
            assert S.BoardExport.model_validate(data).exported_at.tzinfo is not None
            assert data["board"] == board
        else:
            assert result.headers["content-type"].startswith("text/markdown")
            for c in board["characters"]:
                assert c["name"] in result.text
            for p in board["plotlines"]:
                assert p["title"] in result.text
            assert not re.search(r"\b[cbre]_[A-Za-z0-9]+", result.text)
            for title in ("结构分段", "人物", "人物关系", "剧情线", "伏笔", "设定", "章节概要"):
                assert f"## {title}" in result.text
            assert result.text.count("**外貌**：") == sum(bool(c["appearance"]) for c in board["characters"])


def test_roundtrip_remaps_all_ids_and_preserves_user_edits(client, app, demo):
    url = f"/api/books/{demo}"
    original = client.get(url + "/board").json()
    character = original["characters"][0]
    client.patch(url + "/cards/" + character["id"], json={"summary": "用户修订"})
    client.post(url + "/cards", json={"kind": "setting", "name": "手建地点", "chapters": [1]})
    # POV may be a free name or an id; exercise both forms.
    with app.state.store._db() as db:
        digest = json.loads(db.execute("SELECT digest FROM chapters WHERE book_id=? AND idx=1", (demo,)).fetchone()[0])
        digest["pov"] = character["id"]
        db.execute("UPDATE chapters SET digest=? WHERE book_id=? AND idx=1", (json.dumps(digest), demo))
    data = client.get(url + "/export?format=json").json()
    response = upload(client, data)
    assert response.status_code == 201, response.text
    book = response.json()
    assert book["id"] != demo and not book["is_demo"] and book["status"] == "ready" and book["job"] is None
    copy = client.get(f"/api/books/{book['id']}/board").json()
    assert normalized(data["board"]) == normalized(copy)
    old_ids = {c["id"] for group in GROUPS for c in data["board"][group]}
    new_ids = {c["id"] for group in GROUPS for c in copy[group]}
    assert old_ids.isdisjoint(new_ids) and len(old_ids) == len(new_ids)
    assert copy["characters"][0]["user_edited"]
    assert next(s for s in copy["settings"] if s["name"] == "手建地点")["origin"] == "user"
    assert all(c["content"] == "" for c in app.state.store.chapters_raw(book["id"]))
    assert client.post(f"/api/books/{book['id']}/analyze?fresh=true").status_code == 409
    assert client.get(f"/api/books/{book['id']}").json()["job"] is None
    second = upload(client, data)
    assert second.status_code == 201 and second.json()["id"] != book["id"]
    assert client.get(url + "/board").json() == data["board"]


def test_actual_analysis_export_excludes_body_and_does_not_restore_job(client, app, book_id):
    url = f"/api/books/{book_id}"
    body = app.state.store.chapters_raw(book_id)[0]["content"]
    client.post(url + "/analyze")
    run_pending(app)
    result = client.get(url + "/export?format=json")
    assert body not in result.text and '"content"' not in result.text and '"extraction"' not in result.text
    assert result.json()["board"]["book"]["job"]["status"] == "done"
    imported = upload(client, result.json()).json()
    copied = client.get(f"/api/books/{imported['id']}/board").json()
    assert normalized(copied) == normalized(result.json()["board"])
    assert imported["job"] is None


@pytest.mark.parametrize("damage", ["format", "version", "bool-version", "timestamp", "missing-board",
    "duplicate", "missing-id", "wrong-character", "wrong-plotline", "wrong-chapter", "wrong-act",
    "nonsequential", "negative-words", "wrong-card-kind"])
def test_invalid_backups_fail_without_writes(client, demo, damage):
    data = client.get(f"/api/books/{demo}/export?format=json").json()
    board = data["board"]
    if damage == "format": data["format"] = "other"
    elif damage == "version": data["version"] = 2
    elif damage == "bool-version": data["version"] = True
    elif damage == "timestamp": data["exported_at"] = "private-invalid-time"
    elif damage == "missing-board": del data["board"]
    elif damage == "duplicate": board["characters"][1]["id"] = board["characters"][0]["id"]
    elif damage == "missing-id": board["characters"][0]["id"] = ""
    elif damage == "wrong-character": board["relationships"][0]["source"] = "private-invalid-id"
    elif damage == "wrong-plotline": board["events"][0]["plotlines"] = [board["characters"][0]["id"]]
    elif damage == "wrong-chapter": board["events"][0]["chapter"] = 999
    elif damage == "wrong-act": board["overview"]["acts"][0].update(start=2, end=1)
    elif damage == "nonsequential": board["chapters"][0]["index"] = 2
    elif damage == "negative-words": board["chapters"][0]["words"] = -1
    elif damage == "wrong-card-kind": board["characters"][0]["kind"] = "setting"
    before = client.get("/api/books").json()
    result = upload(client, data)
    assert result.status_code == 422
    assert result.json() == {"detail": "备份文件无效，请检查格式、版本和内部引用。"}
    assert client.get("/api/books").json() == before


def test_bad_upload_size_and_format(client, app, demo):
    for raw in (b"not-json", b'{"private-novel":', b"\xff"):
        assert upload(client, raw).status_code == 422
    app.state.settings.max_upload_bytes = 8
    assert upload(client, b" " * 9).status_code == 422
    assert client.get(f"/api/books/{demo}/export?format=html").status_code == 422
    assert client.get("/api/books/missing/export").status_code == 404


def test_export_owner_check(client, app, demo):
    app.dependency_overrides[current_user] = lambda: "other"
    try:
        for fmt in ("md", "json"):
            assert client.get(f"/api/books/{demo}/export?format={fmt}").status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_import_is_atomic_and_cannot_overwrite_existing_ids(client, app, demo):
    board = app.state.store.board("local", demo)
    before = app.state.store.count_books()
    # Direct storage misuse collides with existing cards; the book and chapters roll back too.
    with pytest.raises(sqlite3.IntegrityError):
        app.state.store.import_board("local", board)
    assert app.state.store.count_books() == before
    assert app.state.store.board("local", demo) == board


def test_no_text_after_deleting_chapters_cannot_enqueue(client, book_id):
    for _ in range(2):
        assert client.delete(f"/api/books/{book_id}/chapters/1").status_code == 200
    assert client.post(f"/api/books/{book_id}/analyze").status_code == 409


def test_markdown_escapes_content_and_includes_unassigned_events():
    board = S.Board(book=S.Book(id="b", title='<script>bad</script>'), overview=S.Overview(),
                    chapters=[S.ChapterDigest(index=1, title="开端")],
                    characters=[S.Character(id="c_one", name="甲", importance=10),
                                S.Character(id="c_two", name="乙", importance=90)],
                    relationships=[], plotlines=[], foreshadowings=[], settings=[],
                    events=[S.Event(id="c_event", chapter=1, title="相遇|离去\n下一行", characters=["c_one"])])
    md = markdown(board)
    assert "<script>" not in md and "&lt;script&gt;" in md
    assert "相遇\\|离去<br>下一行" in md
    assert md.index("### 乙") < md.index("### 甲")
    assert "未归入剧情线的事件" in md and "c_one" not in md
    assert "**作者**" not in md and "**身份**" not in md
    header = attachment('a\r\n/\\"name', "md")
    assert "\r" not in header and "\n" not in header
