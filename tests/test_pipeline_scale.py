"""T3 自包含测试。使用 --noconftest，避免依赖正在由 T1 重建的共享夹具。"""

import asyncio
import importlib
import logging
import re
from collections import Counter
from unittest.mock import patch

import httpx
import pytest

# config 的模块级默认值同样不得在测试收集时读取 .env。
with patch("pydantic_settings.sources.providers.dotenv.DotEnvSettingsSource._read_env_files", return_value={}):
    from server import config
    from server import schemas as S
    from server.llm import LLMError, OpenAICompatLLM, Usage, call_with_retry
    from server.pipeline import prompts as P
    from server.pipeline.estimate import estimate
    from server.pipeline.runner import Analysis, run_job
    from server.pipeline.scaling import combine_characters, packets, prune_events, windows
    from server.store import Store
    from scripts.eval_pipeline import render_report, statistics


class FakeLLM:
    provider = "fake"
    model = "scale-test"

    def __init__(self, *, failures=(), fatal=False, long_notes=False):
        self.requests = []
        self.failures = set(failures)
        self.fatal = fatal
        self.long_notes = long_notes
        self.cast_maps = 0
        self.window_number = 0

    async def json(self, system, user):
        self.requests.append((system, user))
        if system == P.EXTRACT_SYSTEM:
            index = int(re.search(r"第 (\d+) 章", user)[1])
            if self.fatal or index in self.failures:
                raise LLMError("模拟服务暂时不可用。", retryable=not self.fatal)
            self.window_number += 1
            body = user.split("---\n", 1)[1]
            name = "阿明" if index <= 150 else "李明"
            note = "寻找失踪家人。" * (50 if self.long_notes else 1)
            data = {
                "summary": f"第{index}章" + note, "tension": 60, "pov": name,
                "characters": [{"name": name, "aliases": [] if name == "阿明" else ["阿明"],
                                "facts": [f"窗口{self.window_number}", note], "quote": body[:8]}],
                "events": [{"title": f"事件{index}-{self.window_number}", "summary": note,
                            "characters": [name], "weight": 3}],
                "relationships": [{"a": name, "b": "长老", "label": "师徒", "note": note}],
                "foreshadowing": [{"title": "旧信", "type": "plant", "detail": note}],
                "settings": [{"name": "古城", "category": "location", "description": note}],
            }
        elif system == P.CAST_SYSTEM:
            self.cast_maps += 1
            data = {"characters": [{"name": "阿明" if self.cast_maps == 1 else "李明",
                                    "aliases": [] if self.cast_maps == 1 else ["阿明"],
                                    "role": "protagonist", "importance": 90}]}
        elif system == P.CAST_MERGE_SYSTEM:
            data = {"characters": [{"name": "李明", "aliases": ["阿明"], "role": "protagonist"}]}
        elif system == P.PLOT_SYSTEM:
            ids = list(dict.fromkeys(re.findall(r"E\d+-\d+", user)))
            data = {"overview": {"logline": "寻找身世"},
                    "plotlines": [{"title": "寻亲", "type": "main", "events": ids}],
                    "events": [{"id": eid, "beat": "turn", "weight": 4} for eid in ids]}
        elif system == P.PLOT_MERGE_SYSTEM:
            refs = list(dict.fromkeys(re.findall(r"L\d+", user)))
            data = {"overview": {"logline": "归并后的全书"},
                    "plotlines": [{"title": "全书寻亲", "type": "main", "events": refs}]}
        elif system in (P.THREADS_SYSTEM, P.THREADS_MERGE_SYSTEM):
            data = {"relationships": [], "settings": [{"name": "古城", "category": "location"}],
                    "foreshadowings": [{"title": "旧信", "plant": {"chapter": 1, "detail": "信"},
                                        "payoffs": ([{"chapter": 300, "detail": "寻到家人"}]
                                                    if system == P.THREADS_MERGE_SYSTEM else []),
                                        "status": "resolved" if system == P.THREADS_MERGE_SYSTEM else "open"}]}
        else:
            raise AssertionError("未知提示词")
        return data, Usage(10, 5)


@pytest.fixture
def cfg(tmp_path):
    return config.Settings(_env_file=None, XUMAI_DATA_DIR=tmp_path, XUMAI_SEED_DEMO=False,
                           LLM_PROVIDER="openai", OPENAI_API_KEY="", DEEPSEEK_API_KEY="")


@pytest.fixture(autouse=True)
def no_wait_or_network(monkeypatch):
    async def no_sleep(_):
        return None

    async def forbidden(*args, **kwargs):
        raise AssertionError("测试不得发送真实网络请求")

    monkeypatch.setattr("server.llm.asyncio.sleep", no_sleep)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", forbidden)


def make_analysis(cfg, fake=None, count=3, content="阿明走进古城。", **changes):
    cfg = cfg.model_copy(update=changes)
    store = Store(cfg.db_path)
    book_id = store.create_book("local", "测试作品", [(f"第{i}章", content) for i in range(1, count + 1)])
    job = store.enqueue_job("local", book_id)
    store.claim_job()
    return Analysis(store, fake or FakeLLM(), cfg, job.id, book_id)


def drive(analysis):
    return asyncio.run(run_job(analysis.store, analysis.llm, analysis.settings,
                               analysis.job_id, analysis.book_id))


def test_300_chapters_are_batched_and_bounded(cfg):
    fake = FakeLLM(long_notes=True)
    a = make_analysis(cfg, fake, count=300, content="甲" * 5000)
    result = drive(a)
    board = a.store.board("local", a.book_id)
    assert board.book.status == "ready"
    assert len(board.chapters) == 300
    assert board.book.word_count == 1500000
    counts = Counter(system for system, _ in fake.requests)
    for system in (P.CAST_SYSTEM, P.PLOT_SYSTEM, P.THREADS_SYSTEM):
        assert counts[system] > 1
    for system in (P.CAST_MERGE_SYSTEM, P.PLOT_MERGE_SYSTEM, P.THREADS_MERGE_SYSTEM):
        assert counts[system] >= 1
    assert all(len(s) + len(u) <= 60000 for s, u in fake.requests if s != P.EXTRACT_SYSTEM)
    cast_requests = [u for s, u in fake.requests if s == P.CAST_SYSTEM]
    assert "阿明" in cast_requests[1].split("人物笔记：\n", 1)[1].split("第", 1)[0]
    assert len(board.characters) == 1
    assert {board.characters[0].name, *board.characters[0].aliases} == {"李明", "阿明"}
    assert len(board.characters[0].chapters) == 300
    assert len(board.events) == 300
    assert all(e.beat == "turn" and e.weight == 4 and e.plotlines for e in board.events)
    assert len(board.plotlines) == 1
    assert board.plotlines[0].title == "全书寻亲"
    assert board.foreshadowings[0].status == "resolved"
    assert result.discarded_items == 0


@pytest.mark.parametrize("content,limit", [("一二\n三四\n五六", 4), ("甲" * 21, 5), ("\n" * 9, 3), ("", 10)])
def test_windows_preserve_every_character(content, limit):
    parts = windows(content, limit)
    assert "".join(parts) == content
    assert all(len(part) <= limit for part in parts)
    if content == "一二\n三四\n五六":
        assert parts == ["一二\n", "三四\n", "五六"]


def test_long_chapter_merges_facts_and_events_without_summary_call(cfg):
    fake = FakeLLM()
    a = make_analysis(cfg, fake, count=1, content="阿明走进古城。\n" * 30, chapter_char_limit=50)
    result = drive(a)
    cached = a.store.chapters_raw(a.book_id)[0]["extraction"]
    parts = [u.split("---\n", 1)[1] for s, u in fake.requests if s == P.EXTRACT_SYSTEM]
    assert len(parts) > 1
    assert "".join(parts) == a.store.chapters_raw(a.book_id)[0]["content"]
    assert len(cached["characters"]) == 1
    assert len([f for f in cached["characters"][0]["facts"] if f.startswith("窗口")]) == len(parts)
    assert len(cached["events"]) == len(parts)
    assert [e["title"] for e in cached["events"]] == [f"事件1-{n}" for n in range(1, len(parts) + 1)]
    assert len(cached["summary"]) <= 1500
    assert result.calls == len(parts) + 3


def test_short_book_keeps_six_card_structure_without_reduce_calls(cfg):
    fake = FakeLLM()
    a = make_analysis(cfg, fake)
    drive(a)
    board = a.store.board("local", a.book_id)
    assert board.book.status == "ready"
    assert len(fake.requests) == 6
    assert len(board.characters) == 1 and len(board.events) == 3
    assert len(board.plotlines) == 1 and len(board.settings) == 1
    assert all(c.summary and c.characters for c in board.chapters)
    assert all(e.characters and e.plotlines for e in board.events)
    assert board.characters[0].evidence


@pytest.mark.parametrize("count,failed,expected", [(20, [2], "ready"), (20, [1, 2], "failed"),
                                                  (19, [1], "failed"), (220, range(1, 12), "failed")])
def test_chapter_failure_threshold(cfg, count, failed, expected):
    fake = FakeLLM(failures=failed)
    a = make_analysis(cfg, fake, count=count)
    drive(a)
    board = a.store.board("local", a.book_id)
    assert board.book.status == expected
    assert all(ch["extraction"] is None for ch in a.store.chapters_raw(a.book_id) if ch["idx"] in failed)
    assert all(ch["extraction"] for ch in a.store.chapters_raw(a.book_id) if ch["idx"] not in failed)
    if expected == "ready":
        assert board.chapters[1].summary == ""
        assert "有 1 章未读完" in board.book.job.message
        assert board.book.job.status == "done"
    else:
        assert board.book.job.status == "failed"
        assert "超过容错范围" in board.book.job.error


def test_resume_only_retries_unfinished_chapter(cfg):
    a = make_analysis(cfg, FakeLLM(failures=[2]), count=20)
    drive(a)
    fake = FakeLLM()
    job = a.store.enqueue_job("local", a.book_id)
    a.store.claim_job()
    asyncio.run(run_job(a.store, fake, cfg, job.id, a.book_id))
    requests = [u for s, u in fake.requests if s == P.EXTRACT_SYSTEM]
    assert len(requests) == 1 and "第 2 章" in requests[0]
    assert a.store.board("local", a.book_id).chapters[1].summary


def test_fatal_error_stops_other_chapters_immediately(cfg):
    fake = FakeLLM(fatal=True)
    a = make_analysis(cfg, fake, count=20, llm_concurrency=1)
    drive(a)
    assert a.store.get_book("local", a.book_id).job.status == "failed"
    # 各任务在发请求之前检查取消；不可重试错误须阻止排队中的调用。
    assert len(fake.requests) == 1


def test_pruning_preserves_chapters_line_endpoints_and_high_weights():
    events = [S.Event(id=f"E{ch}-{n}", chapter=ch, title=f"{ch}-{n}", weight=5 if n == 2 else 1,
                      plotlines=["main"] if n == 0 else []) for ch in range(1, 51) for n in range(4)]
    kept = prune_events(events, 50)
    ids = {e.id for e in kept}
    assert len(kept) == 120
    assert {e.chapter for e in kept} == set(range(1, 51))
    assert {"E1-0", "E50-0"} <= ids
    assert {f"E{ch}-2" for ch in range(1, 51)} <= ids
    assert kept == [e for e in events if e.id in ids]


def test_mandatory_events_can_exceed_soft_cap():
    events = [S.Event(id=str(i), title=str(i), chapter=1, weight=1, plotlines=[str(i)]) for i in range(130)]
    assert len(prune_events(events, 1)) == 130


def test_finalize_prunes_and_keeps_user_cards(cfg):
    a = make_analysis(cfg, count=1)
    kept = a.store.create_card("local", a.book_id, S.Character(name="李明", aliases=["阿明"],
                                                              origin="user", user_edited=True))
    a.chapters = a.store.chapters_raw(a.book_id)
    a.chapters[0]["extraction"] = {"summary": "摘要", "characters": [{"name": "阿明"}]}
    events = {f"E1-{i}": {"chapter": 1, "title": str(i), "characters": ["阿明"], "weight": 3}
              for i in range(200)}
    a._finalize([{"name": "阿明"}], events,
                {"plotlines": [{"title": "线", "events": list(events)}]}, {})
    board = a.store.board("local", a.book_id)
    assert len(board.events) == 120
    assert board.events[0].title == "0" and board.events[-1].title == "199"
    assert board.characters == [kept]
    assert all(e.characters == [kept.id] for e in board.events)


def test_429_exponential_backoff_and_jitter(monkeypatch):
    sleeps = []
    fake = FakeLLM()
    calls = 0

    async def limited(system, user):
        nonlocal calls
        calls += 1
        raise LLMError("服务繁忙", status_code=429)

    async def sleep(delay):
        sleeps.append(delay)

    fake.json = limited
    monkeypatch.setattr("server.llm.asyncio.sleep", sleep)
    monkeypatch.setattr("server.llm.random.uniform", lambda a, b: 0.5)
    with pytest.raises(LLMError):
        asyncio.run(call_with_retry(fake, "", "", attempts=4))
    assert calls == 4
    assert sleeps == [2.0, 3.5, 6.5]


def test_http_client_is_reused_and_closed(monkeypatch):
    clients = []

    def factory(**kwargs):
        client = real_client(transport=httpx.MockTransport(handler), **kwargs)
        clients.append(client)
        return client

    def handler(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok":true}'}}],
                                        "usage": {"prompt_tokens": 11, "completion_tokens": 7}})

    real_client = httpx.AsyncClient
    monkeypatch.setattr("server.llm.httpx.AsyncClient", factory)

    async def run():
        llm = OpenAICompatLLM("openai", "fake-key", "https://model.invalid", "fake", 5)
        for _ in range(2):
            data, usage = await llm.json("", "")
            assert data == {"ok": True} and usage == Usage(11, 7)
        assert len(clients) == 1 and not clients[0].is_closed
        await llm.aclose()
        assert clients[0].is_closed

    asyncio.run(run())


def test_estimate_route_uses_app_settings_and_checks_owner(cfg, monkeypatch):
    fake = FakeLLM()
    # main 的模块级演示 app 也只许使用临时目录和假模型。
    monkeypatch.setattr(config, "settings", cfg)
    monkeypatch.setattr("server.llm.build_llm", lambda _: fake)
    main = importlib.import_module("server.main")
    local_cfg = cfg.model_copy(update={"chapter_char_limit": 5})
    app = main.create_app(local_cfg, llm=fake, worker=False)
    bid = app.state.store.create_book("local", "书", [("章", "甲" * 13)])
    other = app.state.store.create_book("other", "他人作品", [("章", "秘密")])

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get(f"/api/books/{bid}/estimate")
            assert response.status_code == 200
            assert response.json() == estimate(app.state.store.chapters_raw(bid), local_cfg).model_dump()
            assert response.json()["calls"] == 6
            assert response.json()["chars"] == 13
            assert response.json()["prompt_tokens_estimate"] > 0
            for book_id in (other, "missing"):
                assert (await client.get(f"/api/books/{book_id}/estimate")).status_code == 404

    asyncio.run(run())
    assert fake.requests == []


def test_alias_bridge_merges_all_facts():
    cards = [{"name": "甲", "facts": ["甲的事实"]}, {"name": "乙", "facts": ["乙的事实"]},
             {"name": "丙", "aliases": ["甲", "乙"], "facts": ["丙的事实"]}]
    result = combine_characters(cards)
    assert len(result) == 1
    assert set(result[0]["facts"]) == {"甲的事实", "乙的事实", "丙的事实"}
    assert {result[0]["name"], *result[0]["aliases"]} == {"甲", "乙", "丙"}


def test_packets_bound_oversized_notes_without_losing_text():
    chunks = packets(["甲" * 100, "乙" * 5], 20)
    assert all(len(c) <= 20 for c in chunks)
    assert "".join(chunks) == "甲" * 100 + "\n" + "乙" * 5 + "\n"


def test_small_budget_and_oversized_intermediates_remain_bounded(cfg):
    fake = FakeLLM(long_notes=True)
    a = make_analysis(cfg, fake, count=25, synthesis_char_budget=4096)
    drive(a)
    assert a.store.board("local", a.book_id).book.status == "ready"
    assert all(len(s) + len(u) <= 4096 for s, u in fake.requests if s != P.EXTRACT_SYSTEM)


def test_oversized_intermediate_and_invented_events_are_handled(cfg):
    fake = FakeLLM()
    original = fake.json

    async def large(system, user):
        data, usage = await original(system, user)
        if system == P.CAST_SYSTEM:
            data["characters"][0]["arc"] = "人物经历" * 2000
        if system == P.PLOT_MERGE_SYSTEM:
            # 归并调用即使试图篡改节拍或发明事件，代码也只复用原始事件表。
            data["events"] = [{"id": "E999-1", "beat": "climax", "weight": 5}]
        return data, usage

    fake.json = large
    a = make_analysis(cfg, fake, count=30, synthesis_char_budget=4096)
    # 固定长概要促使剧情分批，并确保有超预算的单个人物中间卡片。
    fake.long_notes = True
    drive(a)
    board = a.store.board("local", a.book_id)
    assert board.book.status == "ready"
    assert len(board.events) == 30
    assert all(e.beat == "turn" and e.weight == 4 for e in board.events)
    assert all(len(s) + len(u) <= 4096 for s, u in fake.requests if s != P.EXTRACT_SYSTEM)
    assert sum(s == P.CAST_MERGE_SYSTEM for s, _ in fake.requests) > 1


def test_statistics_on_fake_board():
    board = S.Board(book=S.Book(id="b", title="假书"), overview=S.Overview(), chapters=[],
                    characters=[S.Character(id="a", name="阿明", chapters=[1],
                                             evidence=[S.Evidence(chapter=1, quote="古城")]),
                                S.Character(id="b", name="长老", evidence=[S.Evidence(chapter=1, quote="不存在")])],
                    relationships=[S.Relationship(source="a", target="ghost")],
                    events=[S.Event(id="e", title="事", chapter=1, characters=["ghost"], plotlines=["p"])],
                    plotlines=[S.Plotline(id="p", title="主线"), S.Plotline(id="q", title="空线")],
                    foreshadowings=[S.Foreshadowing(title="信", plant=S.ForeshadowPoint(chapter=1, detail="信"))],
                    settings=[])
    stats = statistics(board, {1: "阿明来到古城"}, discarded_items=7)
    assert stats["evidence_hit_rate"] == 0.5
    assert stats["invalid_character_references"] == 2
    assert stats["characters_without_chapters"] == 1
    assert stats["plotlines_without_events"] == 1
    assert stats["unpaired_foreshadowings"] == 1
    assert stats["discarded_items"] == 7
    report = render_report(board, stats, elapsed=1.25, calls=8)
    assert "50.0%" in report and "1.25 秒" in report and "8" in report
    assert "阿明来到古城" not in report
    empty = board.model_copy(update={"characters": []})
    assert statistics(empty, {})["evidence_hit_rate"] is None


def test_validation_discards_are_exposed_and_evidence_is_checked(cfg):
    a = make_analysis(cfg, count=1)
    a.chapters = a.store.chapters_raw(a.book_id)
    a.chapters[0]["extraction"] = {"characters": [{"name": "阿明", "quote": "原文没有这段"}]}
    a._finalize([{"name": "阿明"}, {"role": "not-a-role"}], {},
                {"plotlines": [{"type": "invalid"}]},
                {"relationships": [{"a": "阿明", "b": "鬼影"}], "settings": [{"category": "invalid"}]})
    assert a.discarded_items == 5
    assert a.store.board("local", a.book_id).characters[0].evidence == []


def test_unexpected_errors_do_not_log_source_text(cfg, caplog):
    fake = FakeLLM()

    async def broken(system, user):
        raise RuntimeError("不得泄漏的小说正文")

    fake.json = broken
    a = make_analysis(cfg, fake)
    with caplog.at_level(logging.ERROR):
        drive(a)
    assert "不得泄漏" not in caplog.text
    assert "不得泄漏" not in a.store.get_book("local", a.book_id).job.error


def test_eval_script_runs_with_fake_and_cleans_temporary_database(tmp_path, monkeypatch):
    from scripts import eval_pipeline

    fake = FakeLLM()
    closed = []

    async def close():
        closed.append(True)

    fake.aclose = close
    monkeypatch.setattr(eval_pipeline, "build_llm", lambda _: fake)
    novel = tmp_path / "小说.txt"
    novel.write_text("第1章 起程\n阿明走进古城。\n第2章 寻找\n阿明找到了旧信。\n第3章 归来\n阿明回到家乡。",
                     encoding="utf-8")
    report = tmp_path / "report.md"
    assert asyncio.run(eval_pipeline.evaluate(novel, "codex", report))
    text = report.read_text(encoding="utf-8")
    assert "耗时" in text and "调用次数（含重试）：6" in text
    assert "证据原文命中率：100.0%" in text
    assert "阿明走进古城。" not in text
    assert closed == [True]
    assert not list(tmp_path.glob("**/*.sqlite3"))


@pytest.mark.parametrize("status", [401, 403, 429, 503])
def test_http_errors_are_sanitized_and_classified(status, monkeypatch):
    real_client = httpx.AsyncClient
    monkeypatch.setattr("server.llm.httpx.AsyncClient", lambda **kw: real_client(
        transport=httpx.MockTransport(lambda _: httpx.Response(status, text="模型原始秘密")), **kw))

    async def run():
        llm = OpenAICompatLLM("openai", "fake-secret", "https://model.invalid", "fake", 5)
        try:
            with pytest.raises(LLMError) as exc:
                await llm.json("小说秘密", "正文秘密")
            assert exc.value.retryable == (status in (429, 503))
            assert "秘密" not in str(exc.value) and "fake-secret" not in str(exc.value)
            if status == 429:
                assert exc.value.status_code == 429
        finally:
            await llm.aclose()

    asyncio.run(run())
