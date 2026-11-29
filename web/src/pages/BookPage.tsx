import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, resetDemo, STATIC_DEMO, type Board, type Book, type ChapterText } from "../api";
import { CardDrawer, type DrawerTarget } from "../board/CardDrawer";
import { BookHero } from "../board/Hero";
import { Palette } from "../board/Palette";
import { Replay } from "../board/Replay";
import {
  ChaptersView, CharactersView, ForeshadowView, OverviewView, PlotView, RelationsView, SettingsView,
} from "../board/Views";
import { formatWords, indexBoard } from "../lib";
import { BoardContext, Drawer, Empty, toast, type BoardCtx } from "../ui";

const TABS = [
  ["overview", "总览"], ["characters", "人物"], ["relations", "关系"], ["plot", "剧情"],
  ["foreshadow", "伏笔"], ["settings", "设定"], ["chapters", "章节"],
] as const;

const STAGES = [
  ["extract", "逐章阅读"], ["cast", "整理人物"], ["plot", "梳理剧情"], ["threads", "连接关系与伏笔"], ["finalize", "生成图谱"],
] as const;

export function BookPage() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") ?? "overview";
  const [board, setBoard] = useState<Board | null>(null);
  const [error, setError] = useState("");
  const [target, setTarget] = useState<DrawerTarget | null>(null);
  const [reading, setReading] = useState<number | null>(null);
  const [palette, setPalette] = useState(false);
  const [replay, setReplay] = useState(false);
  const [heroKey, setHeroKey] = useState(0);
  const tabsRef = useRef<HTMLDivElement>(null);
  const [ink, setInk] = useState({ left: 0, width: 0 });

  const reload = useCallback(async () => {
    try {
      setBoard(await api.board(id));
    } catch (e) {
      setError((e as Error).message);
    }
  }, [id]);
  useEffect(() => { setBoard(null); setError(""); void reload(); }, [reload]);

  // 拆解进行中：只轮询轻量的作品状态，完成后再取整张图谱。
  const status = board?.book.status;
  const busy = status === "queued" || status === "analyzing";
  useEffect(() => {
    if (!busy) return;
    const timer = setInterval(async () => {
      try {
        const book = await api.book(id);
        if (book.status === "queued" || book.status === "analyzing") setBoard((b) => (b ? { ...b, book } : b));
        else await reload();
      } catch { /* 网络抖动时保持上一次状态，下一轮再试 */ }
    }, 1500);
    return () => clearInterval(timer);
  }, [busy, id, reload]);

  const ctx = useMemo<BoardCtx | null>(() => board && {
    board, idx: indexBoard(board), reload,
    open: (card) => setTarget({ mode: "edit", card }),
    create: (kind, preset) => setTarget({ mode: "new", kind, preset }),
    read: setReading,
  }, [board, reload]);

  const hasResult = !!board && board.characters.length + board.events.length > 0;
  const showBoard = hasResult && !busy;

  // 快捷键：⌘K / Ctrl+K / 「/」搜索，数字键 1–7 切换视图。
  useEffect(() => {
    if (!showBoard) return;
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      const typing = el.closest("input, textarea, select, [contenteditable]") || document.querySelector(".scrim, .replay");
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setPalette((v) => !v); return; }
      if (typing || e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === "/") { e.preventDefault(); setPalette(true); return; }
      const n = Number(e.key);
      if (n >= 1 && n <= TABS.length) setParams(n === 1 ? {} : { tab: TABS[n - 1][0] });
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [showBoard, setParams]);

  // 标签下方滑动的金线
  useEffect(() => {
    const move = () => {
      const on = tabsRef.current?.querySelector<HTMLElement>("button.on");
      if (on) setInk({ left: on.offsetLeft, width: on.offsetWidth });
    };
    move();
    window.addEventListener("resize", move);
    return () => window.removeEventListener("resize", move);
  }, [tab, showBoard]);

  if (error) return <div className="page"><Empty title="打不开这部作品" hint={error} action={<Link className="btn primary" to="/shelf">回到书架</Link>} /></div>;
  if (!board || !ctx) return <div className="page"><div className="loading">正在展开……</div></div>;

  const { book } = board;
  const edited = board.characters.some((c) => c.user_edited || c.origin === "user")
    || [...board.relationships, ...board.plotlines, ...board.events, ...board.foreshadowings, ...board.settings].some((c) => c.user_edited || c.origin === "user");
  // 切换标签时停在标签栏处，不把人甩回山水页头的顶端。
  const go = (t: string) => {
    setParams(t === "overview" ? {} : { tab: t });
    const bar = document.querySelector<HTMLElement>(".tabs-bar");
    if (bar && window.scrollY > bar.offsetTop) window.scrollTo({ top: bar.offsetTop });
  };

  async function start(fresh = false) {
    try {
      await api.analyze(id, fresh);
      await reload();
    } catch (e) {
      toast((e as Error).message, "error");
    }
  }
  async function remove() {
    if (!confirm(`删除《${book.title}》及其全部拆解结果？此操作不可撤销。`)) return;
    await api.deleteBook(id);
    navigate("/shelf");
  }

  return (
    <BoardContext.Provider value={ctx}>
      <BookHero
        key={`${book.id}-${showBoard}-${heroKey}`}
        seed={book.title}
        compact={!showBoard}
        tension={showBoard ? board.chapters.map((c) => c.tension) : undefined}
        title={book.title}
        logline={showBoard ? board.overview.logline : undefined}
        meta={<>
          {book.author && <span>{book.author}</span>}
          <span>{book.source_kind === "own" ? "我的作品" : "参考作品"}</span>
          <span>{book.chapter_count} 章</span>
          <span>{formatWords(book.word_count)}</span>
          {book.is_demo && <span className="demo">示例</span>}
        </>}
        stats={showBoard ? [[board.characters.length, "人物"], [board.relationships.length, "关系"], [board.plotlines.length, "剧情线"], [board.events.length, "事件"], [board.foreshadowings.length, "伏笔"], [board.settings.length, "设定"]] : undefined}
        top={<>
          <Link to="/" className="brand sm"><i className="brand-mark" />叙脉</Link>
          <Link to="/shelf" className="back">书架</Link>
          <span className="spacer" />
          {showBoard && <button className="btn glass replay-btn" onClick={() => setReplay(true)}><span className="play" aria-hidden />回放拆解</button>}
          {STATIC_DEMO && edited && <button className="btn glass" onClick={async () => { await resetDemo(); await reload(); toast("已还原为原始示例"); }}>还原示例</button>}
          {showBoard && !book.is_demo && <button className="btn glass" onClick={() => confirm("重新拆解会整本重读并重新计费。你手动修改过的卡片会保留。继续吗？") && start(true)}>重新拆解</button>}
          {!(STATIC_DEMO && book.is_demo) && <button className="btn glass" onClick={remove}>删除</button>}
        </>}
      />
      {showBoard && (
        <nav className="tabs-bar">
          <div className="page tabs-row">
            <div className="tabs" role="tablist" ref={tabsRef}>
              {TABS.map(([key, label], i) => (
                <button key={key} role="tab" aria-selected={tab === key} className={tab === key ? "on" : ""} onClick={() => go(key)} title={`快捷键 ${i + 1}`}>{label}</button>
              ))}
              <i className="tabs-ink" style={{ transform: `translateX(${ink.left}px)`, width: ink.width }} aria-hidden />
            </div>
            <span className="spacer" />
            <button className="search-btn" onClick={() => setPalette(true)}><span aria-hidden>⌕</span><span className="label">搜索全书</span><kbd>Ctrl K</kbd></button>
          </div>
        </nav>
      )}

      <main className="page book-body">
        {busy ? <Progress book={book} onCancel={async () => { await api.cancel(id); await reload(); }} />
          : !hasResult ? <Draft board={board} onStart={() => start(false)} />
          : (
            <>
              {status === "failed" && <div className="notice error">上一次重新拆解没有完成：{book.job?.error}　<button className="link" onClick={() => start(false)}>继续</button></div>}
              <div className="tab-pane" key={tab}>
              {tab === "overview" && <OverviewView go={go} />}
              {tab === "characters" && <CharactersView />}
              {tab === "relations" && <RelationsView />}
              {tab === "plot" && <PlotView />}
              {tab === "foreshadow" && <ForeshadowView />}
              {tab === "settings" && <SettingsView />}
              {tab === "chapters" && <ChaptersView />}
              </div>
            </>
          )}
      </main>

      {target && <CardDrawer key={target.mode === "edit" ? target.card.id : `new-${target.kind}`} target={target} onClose={() => setTarget(null)} />}
      {palette && <Palette tabs={TABS} go={go} onClose={() => setPalette(false)} />}
      {replay && <Replay onClose={() => { setReplay(false); setHeroKey((k) => k + 1); window.scrollTo({ top: 0 }); }} />}
      {reading && <Reader bookId={id} index={reading} total={board.chapters.length} onGo={setReading} onClose={() => setReading(null)} />}
    </BoardContext.Provider>
  );
}

/** 导入后的确认页：先让用户核对章节切分，再决定是否开始花钱拆解。 */
function Draft({ board, onStart }: { board: Board; onStart: () => void }) {
  const { book, chapters } = board;
  const failed = book.status === "failed";
  return (
    <div className="draft">
      <div className="draft-main">
        <div className="eyebrow">{failed ? "拆解没有完成" : "导入成功"}</div>
        <h2>{failed ? "可以从中断的地方继续" : `识别出 ${chapters.length} 个章节，共 ${formatWords(book.word_count)}`}</h2>
        {failed
          ? <p className="notice error">{book.job?.error || "发生了未知错误。"}</p>
          : <p>请先在右侧核对章节切分是否正确。确认后开始拆解：模型会逐章阅读全文，整理出人物、关系、剧情线、伏笔和设定。</p>}
        <ul className="draft-facts">
          <li>拆解在后台进行，可以关掉页面，回来时进度还在。</li>
          <li>已读完的章节会被缓存，中断后继续不会重复计费。</li>
          <li>所有结果之后都可以手动修改，重新拆解不会覆盖你的修改。</li>
        </ul>
        <button className="btn primary lg" onClick={onStart}>{failed ? "继续拆解" : "开始拆解"}</button>
      </div>
      <ol className="draft-chapters">
        {chapters.map((c) => <li key={c.index}><span>{String(c.index).padStart(2, "0")}</span><b>{c.title}</b><small>{formatWords(c.words)}</small></li>)}
      </ol>
    </div>
  );
}

function Progress({ book, onCancel }: { book: Book; onCancel: () => void }) {
  const job = book.job;
  const at = Math.max(STAGES.findIndex(([key]) => key === job?.stage), 0);
  const reading = job?.stage === "extract" || job?.stage === "queued" || !job;
  const percent = reading ? (job?.total ? (job.done / job.total) * 70 : 2) : 70 + at * 7.5;
  return (
    <div className="progress">
      <div className="eyebrow">正在拆解</div>
      <h2>{job?.message || "排队中，马上开始"}</h2>
      <div className="bar"><i style={{ width: `${Math.min(percent, 99)}%` }} /></div>
      {job?.total ? (
        <div className="cells" aria-label={`已读完 ${job.done} / ${job.total} 章`}>
          {Array.from({ length: job.total }, (_, i) => (
            <i key={i} className={i < job.done ? "done" : i < job.done + 4 && reading ? "now" : ""} />
          ))}
        </div>
      ) : null}
      <ol className="stages">
        {STAGES.map(([key, label], i) => (
          <li key={key} className={i < at ? "done" : i === at && job?.status === "running" ? "on" : ""}>
            <i>{i < at ? "✓" : i + 1}</i>{label}
            {key === "extract" && job?.total ? <small>{job.done}/{job.total}</small> : null}
          </li>
        ))}
      </ol>
      <p className="muted">可以放心离开这个页面，拆解会在后台继续。{job?.model && `　当前模型：${job.model}`}</p>
      <button className="btn ghost" onClick={onCancel}>取消拆解</button>
    </div>
  );
}

function Reader({ bookId, index, total, onGo, onClose }: {
  bookId: string; index: number; total: number; onGo: (n: number) => void; onClose: () => void;
}) {
  const [chapter, setChapter] = useState<ChapterText | null>(null);
  useEffect(() => {
    setChapter(null);
    api.chapter(bookId, index).then(setChapter).catch((e) => toast((e as Error).message, "error"));
  }, [bookId, index]);
  return (
    <Drawer
      wide onClose={onClose}
      title={<><span className="drawer-kind">第 {index} 章</span>{chapter?.title ?? ""}</>}
      footer={<>
        <button className="btn ghost" disabled={index <= 1} onClick={() => onGo(index - 1)}>← 上一章</button>
        <span className="spacer" />
        <button className="btn ghost" disabled={index >= total} onClick={() => onGo(index + 1)}>下一章 →</button>
      </>}
    >
      {!chapter ? <div className="loading">加载中……</div>
        : chapter.content ? <article className="reader">{chapter.content.split(/\n+/).map((p, i) => <p key={i}>{p}</p>)}</article>
        : <Empty title="这部示例作品不附带原文" hint="导入你自己的文件后，这里可以对照阅读每一章的正文。" />}
    </Drawer>
  );
}
