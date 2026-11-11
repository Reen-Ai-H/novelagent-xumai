from collections import Counter

import pytest

from conftest import run_pending
from server import schemas as S
from server.llm import LLMError
from server.store import Store


def analyze(app, book_id):
    app.state.store.enqueue_job("local", book_id)
    result = run_pending(app)
    return result, app.state.store.board("local", book_id)


def test_full_pipeline(app, fake_llm, book_id):
    result, board = analyze(app, book_id)
    assert (result.status, result.job.status, result.job.stage) == ("ready", "done", "done")
    assert Counter(c[0] for c in fake_llm.calls) == {"extract": 2, "cast": 1, "plot": 1, "threads": 1}
    assert (result.job.prompt_tokens, result.job.completion_tokens) == (55, 35)
    assert (result.job.done, result.job.total, result.job.provider, result.job.model) == (2, 2, "fake", "offline-test")
    assert board.overview.logline == "两位朋友寻找钥匙的秘密。"
    assert len(board.characters) == 2 and len(board.events) == 2
    assert len(board.relationships) == len(board.plotlines) == len(board.foreshadowings) == len(board.settings) == 1
    assert [e.beat for e in board.events] == ["inciting", "turn"]
    assert all(e.plotlines == [board.plotlines[0].id] for e in board.events)
    assert [d.tension for d in board.chapters] == [55, 55]
    assert Store(app.state.store.path).board("local", book_id) == board


def test_resume_reuses_persisted_chapter_cache(app, fake_llm, book_id):
    store = app.state.store
    store.save_extraction(book_id, 1, fake_llm.responses["extract"])
    job = store.enqueue_job("local", book_id)
    store.claim_job()  # Simulate process interruption after a persisted chapter.
    result = run_pending(app)
    assert result.job.id == job.id and result.job.status == "done"
    extracts = [user for stage, _, user in fake_llm.calls if stage == "extract"]
    assert len(extracts) == 1 and "第 2 章" in extracts[0]
    assert "林舟" in extracts[0]  # Cached first chapter supplies the roster.
    fake_llm.calls.clear()
    assert analyze(app, book_id)[0].status == "ready"
    assert all(stage != "extract" for stage, _, _ in fake_llm.calls)


def test_alias_mapping_and_verified_evidence(app, fake_llm, book_id):
    _, board = analyze(app, book_id)
    hero = next(c for c in board.characters if c.name == "林舟")
    friend = next(c for c in board.characters if c.name == "小雨")
    assert hero.aliases == ["阿舟"] and hero.chapters == [1, 2]
    assert [e.quote for e in hero.evidence] == ["林舟走过旧桥"] * 2
    assert all(c.characters == [hero.id, friend.id] for c in board.chapters)
    assert all(e.characters == [hero.id, friend.id] for e in board.events)
    assert board.relationships[0].source == hero.id
    assert board.foreshadowings[0].characters == [hero.id]
    assert board.plotlines[0].characters == [hero.id, friend.id]


def test_fabricated_quote_is_not_evidence(app, fake_llm, book_id):
    fake_llm.responses["extract"]["characters"][0]["quote"] = "原文没有出现的引语"
    _, board = analyze(app, book_id)
    hero = next(c for c in board.characters if c.name == "林舟")
    assert hero.evidence == []
    assert next(c for c in board.characters if c.name == "小雨").evidence


def test_bad_entries_are_discarded(app, fake_llm, book_id):
    fake_llm.responses["cast"]["characters"] += [None, "bad", {"name": "坏人物", "role": "king"}, {"aliases": []}]
    fake_llm.responses["plot"]["plotlines"] += [None, {"title": "坏剧情", "type": "invalid"}]
    fake_llm.responses["threads"]["relationships"] += [{"a": "不存在", "b": "小雨"},
        {"a": "林舟", "b": "林舟"}, {"a": "林舟", "b": "小雨", "category": "invalid"}]
    fake_llm.responses["threads"]["foreshadowings"] += [{"title": "坏伏笔"}, "bad"]
    fake_llm.responses["threads"]["settings"] += [{"name": "坏设定", "category": "invalid"}]
    result, board = analyze(app, book_id)
    assert result.status == "ready"
    assert {c.name for c in board.characters} == {"林舟", "小雨"}
    assert [c.title for c in board.plotlines] == ["寻钥"]
    assert [c.title for c in board.foreshadowings] == ["铜钥匙"]
    assert [c.name for c in board.settings] == ["旧桥"]


def test_rerun_preserves_user_changes_without_duplicates(app, fake_llm, book_id):
    store = app.state.store
    _, before = analyze(app, book_id)
    hero = next(c for c in before.characters if c.name == "林舟")
    hero = store.patch_card("local", book_id, hero.id, {"summary": "用户的人物判断"})
    line = store.patch_card("local", book_id, before.plotlines[0].id, {"summary": "用户剧情判断"})
    event = store.patch_card("local", book_id, before.events[0].id, {"summary": "用户事件判断"})
    relation = store.patch_card("local", book_id, before.relationships[0].id, {"description": "用户关系判断"})
    manual = store.create_card("local", book_id, S.Setting(name="旧桥", origin="user", description="用户设定"))
    # Actually reread every chapter, rather than just reusing cached extractions.
    store.clear_extractions(book_id)
    fake_llm.calls.clear()
    _, after = analyze(app, book_id)
    assert [c for c in after.characters if c.name == "林舟"] == [hero]
    assert [c for c in after.plotlines if c.title == line.title] == [line]
    assert [c for c in after.events if c.title == event.title and c.chapter == event.chapter] == [event]
    assert after.relationships == [relation]
    assert after.settings == [manual]
    character_ids = {c.id for c in after.characters}
    assert {relation.source, relation.target} <= character_ids
    assert all(e.plotlines == [line.id] for e in after.events)
    assert all(hero.id in e.characters for e in after.events)
    assert Counter(c[0] for c in fake_llm.calls)["extract"] == 2


@pytest.mark.parametrize("stage", ["extract", "cast", "plot", "threads"])
def test_cancellation_does_not_publish(app, fake_llm, book_id, stage):
    store = app.state.store
    original = store.create_card("local", book_id, S.Character(name="已有分析"))

    def cancel(current):
        if current == stage:
            store.cancel_job("local", book_id)

    fake_llm.hook = cancel
    result, board = analyze(app, book_id)
    assert result.job.status == "cancelled"
    assert board.characters == [original]
    assert board.overview == S.Overview()
    assert board.book.status == "ready"


def test_unavailable_model_fails_in_chinese(app, book_id):
    app.state.llm = None
    result, board = analyze(app, book_id)
    assert (result.status, result.job.status, result.job.stage) == ("failed", "failed", "failed")
    assert "还没有配置可用的模型" in result.job.error
    assert board.characters == []


def test_model_error_is_recorded_and_cache_survives(app, fake_llm, book_id):
    fake_llm.responses["cast"] = LLMError("模型 API Key 无效或没有权限。", retryable=False)
    result, board = analyze(app, book_id)
    assert result.job.status == "failed" and result.job.error == "模型 API Key 无效或没有权限。"
    assert all(c["extraction"] is not None for c in app.state.store.chapters_raw(book_id))
    assert board.characters == []


def test_unexpected_error_is_sanitized(app, fake_llm, book_id, caplog):
    fake_llm.responses["cast"] = ValueError("PRIVATE novel body")
    result, _ = analyze(app, book_id)
    assert result.job.status == "failed"
    assert "意外错误" in result.job.error
    assert "PRIVATE" not in result.job.error
    assert "PRIVATE" not in caplog.text
