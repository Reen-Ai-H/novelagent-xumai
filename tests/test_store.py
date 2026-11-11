import sqlite3

import pytest
from pydantic import ValidationError

from server import schemas as S
from server.store import NotFound, Store


@pytest.fixture
def book(store, chapters):
    return store.create_book("local", "旧桥", chapters, author="测试作者", source_kind="own")


def test_book_and_board_round_trip(store, book, chapters):
    reopened = Store(store.path)
    result = reopened.get_book("local", book)
    assert (result.title, result.author, result.source_kind, result.status) == (
        "旧桥", "测试作者", "own", "draft")
    assert result.chapter_count == 2
    assert result.word_count == sum(len("".join(text.split())) for _, text in chapters)
    assert reopened.list_books("local") == [result]
    board = reopened.board("local", book)
    assert S.Board.model_validate_json(board.model_dump_json()) == board
    assert [c.title for c in board.chapters] == [t for t, _ in chapters]
    assert reopened.chapter_text("local", book, 2).content == chapters[1][1]
    assert board.characters == []


def test_patch_book(store, book):
    result = store.patch_book("local", book, S.BookPatch(
        title="桥下", author="新作者", source_kind="reference", overview=S.Overview(logline="故事")))
    assert (result.title, result.author, result.source_kind, result.logline) == (
        "桥下", "新作者", "reference", "故事")
    assert store.board("local", book).overview.logline == "故事"


@pytest.mark.parametrize("card", [
    S.Character(name="林舟"), S.Relationship(source="a", target="b"),
    S.Plotline(title="寻钥"), S.Event(title="相遇", chapter=1),
    S.Foreshadowing(title="钥匙", plant=S.ForeshadowPoint(chapter=1, detail="铜制")),
    S.Setting(name="旧桥"),
])
def test_card_crud(store, book, card):
    created = store.create_card("local", book, card)
    assert created.id
    assert created.model_dump(exclude={"id"}) == card.model_dump(exclude={"id"})
    edited = store.patch_card("local", book, created.id, {"evidence": [{"chapter": 1, "quote": "桥上"}]})
    assert edited.id == created.id and edited.user_edited
    assert edited.evidence == [S.Evidence(chapter=1, quote="桥上")]
    assert store.kept_cards(book) == [edited]
    store.delete_card("local", book, created.id)
    assert store.kept_cards(book) == []
    with pytest.raises(NotFound):
        store.delete_card("local", book, created.id)


@pytest.mark.parametrize("patch", [{"importance": 101}, {"importance": -1}, {"role": "king"},
                                       {"name": None}, {"evidence": [{"chapter": 0, "quote": "桥"}]}])
def test_invalid_patch_rolls_back(store, book, patch):
    card = store.create_card("local", book, S.Character(name="林舟"))
    with pytest.raises(ValidationError):
        store.patch_card("local", book, card.id, patch)
    assert store.board("local", book).characters == [card]


def test_patch_cannot_change_identity_or_provenance(store, book):
    card = store.create_card("local", book, S.Character(name="林舟"))
    patched = store.patch_card("local", book, card.id, {
        "id": "stolen", "kind": "event", "origin": "user", "user_edited": False,
        "summary": "用户笔记",
    })
    assert (patched.id, patched.kind, patched.origin, patched.user_edited) == (card.id, "character", "ai", True)
    assert patched.summary == "用户笔记"


def test_publish_preserves_manual_cards_and_replaces_ai(store, book):
    edited = store.create_card("local", book, S.Character(name="林舟"))
    edited = store.patch_card("local", book, edited.id, {"summary": "用户笔记"})
    manual = store.create_card("local", book, S.Setting(name="手建地点", origin="user"))
    stale = store.create_card("local", book, S.Character(name="旧人物"))
    new = S.Character(id="c_new", name="小雨")
    store.publish_analysis(book, S.Overview(logline="新故事"), [
        S.ChapterDigest(index=1, title="ignored", summary="相遇", tension=42)], [new])
    result = store.board("local", book)
    assert result.book.status == "ready"
    assert result.overview.logline == "新故事"
    assert {c.id: c for c in result.characters} == {edited.id: edited, new.id: new}
    assert result.settings == [manual]
    assert stale.id not in {c.id for c in result.characters}
    assert (result.chapters[0].title, result.chapters[0].summary, result.chapters[0].tension) == (
        "第一章 相遇", "相遇", 42)


def test_jobs_enqueue_claim_resume_and_cancel(store, book):
    assert store.claim_job() is None
    job = store.enqueue_job("local", book)
    assert job.status == "queued"
    assert store.enqueue_job("local", book).id == job.id
    assert store.get_book("local", book).status == "queued"
    assert store.claim_job() == (job.id, book)
    assert store.claim_job() == (job.id, book)
    assert store.get_book("local", book).status == "analyzing"
    store.update_job(job.id, done=1, add_prompt_tokens=10, add_completion_tokens=5)
    store.update_job(job.id, add_prompt_tokens=3)
    result = store.get_book("local", book).job
    assert (result.done, result.prompt_tokens, result.completion_tokens) == (1, 13, 5)
    store.cancel_job("local", book)
    assert store.job_status(job.id) == "cancelled"
    assert store.get_book("local", book).status == "draft"
    assert store.claim_job() is None
    assert store.enqueue_job("local", book).id != job.id


def test_cancel_with_existing_result(store, book):
    store.create_card("local", book, S.Character(name="林舟", origin="user"))
    store.enqueue_job("local", book)
    store.cancel_job("local", book)
    assert store.get_book("local", book).status == "ready"


def test_extraction_cache(store, book):
    store.save_extraction(book, 1, {"summary": "相遇"})
    assert [c["extraction"] for c in Store(store.path).chapters_raw(book)] == [{"summary": "相遇"}, None]
    store.clear_extractions(book)
    assert [c["extraction"] for c in store.chapters_raw(book)] == [None, None]


def test_delete_cascades_only_target_book(store, book, chapters):
    other = store.create_book("local", "另一本", chapters)
    for target in (book, other):
        store.create_card("local", target, S.Character(name="林舟"))
        store.enqueue_job("local", target)
    store.delete_book("local", book)
    with sqlite3.connect(store.path) as db:
        for table in ("books", "chapters", "cards", "jobs"):
            key = "id" if table == "books" else "book_id"
            assert db.execute(f"SELECT count(*) FROM {table} WHERE {key}=?", (book,)).fetchone()[0] == 0
            assert db.execute(f"SELECT count(*) FROM {table} WHERE {key}=?", (other,)).fetchone()[0] > 0


@pytest.mark.parametrize("operation", [
    lambda s, b: s.get_book("stranger", b), lambda s, b: s.board("stranger", b),
    lambda s, b: s.chapter_text("stranger", b, 1),
    lambda s, b: s.patch_book("stranger", b, S.BookPatch(title="stolen")),
    lambda s, b: s.delete_book("stranger", b), lambda s, b: s.enqueue_job("stranger", b),
    lambda s, b: s.cancel_job("stranger", b),
    lambda s, b: s.create_card("stranger", b, S.Character(name="stolen")),
    lambda s, b: s.patch_card("stranger", b, "missing", {}),
    lambda s, b: s.delete_card("stranger", b, "missing"),
])
def test_owner_isolation(store, book, operation):
    with pytest.raises(NotFound):
        operation(store, book)
    assert store.list_books("stranger") == []
    assert store.get_book("local", book).title == "旧桥"
