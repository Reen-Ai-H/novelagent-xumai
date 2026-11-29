import { useEffect, useMemo, useState } from "react";
import type { Role } from "../api";
import { RELATION_LABEL, charColor } from "../lib";
import { Seal, useBoard } from "../ui";

/**
 * 拆解回放：把一次真实拆解的结果，按「第几章第一次出现」重新排成时间线，十几秒放完。
 * 路演时真实拆解要跑好几分钟，回放让观众看清管线每一步做了什么；所有数据都来自当前作品。
 */
const STAGES = ["逐章阅读", "整理人物", "梳理剧情", "连接线索", "生成图谱"] as const;
const INTRO = 900;
const PER_CHAPTER = 560;
const PHASE = 1700;
const OUTRO = 1300;

interface Found { key: string; kind: "人物" | "关系" | "事件" | "伏笔" | "设定"; label: string; sub: string; chapter: number; color: string; seal?: { name: string; role: Role } }

export function Replay({ onClose }: { onClose: () => void }) {
  const { board, idx } = useBoard();
  const [t, setT] = useState(0);
  const n = board.chapters.length;
  const extractEnd = INTRO + n * PER_CHAPTER;
  const total = extractEnd + PHASE * 4 + OUTRO;

  useEffect(() => {
    let frame = 0;
    const start = performance.now();
    const tick = (now: number) => {
      const elapsed = now - start;
      setT(elapsed);
      if (elapsed < total) frame = requestAnimationFrame(tick); else onClose();
    };
    frame = requestAnimationFrame(tick);
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => { cancelAnimationFrame(frame); window.removeEventListener("keydown", onKey); };
  }, [total, onClose]);

  // 每张卡片「第一次能被读到」的章节。
  const found = useMemo(() => {
    const first = new Map<string, number>();
    for (const ch of board.chapters) for (const id of ch.characters) if (!first.has(id)) first.set(id, ch.index);
    for (const c of board.characters) if (!first.has(c.id)) first.set(c.id, Math.min(...c.chapters, n) || 1);
    const items: Found[] = [];
    for (const c of idx.cast) items.push({ key: c.id, kind: "人物", label: c.name, sub: c.identity, chapter: first.get(c.id)!, color: charColor(c.name, c.role), seal: { name: c.name, role: c.role } });
    for (const r of board.relationships) items.push({ key: r.id, kind: "关系", label: `${idx.name(r.source)} · ${idx.name(r.target)}`, sub: r.label || RELATION_LABEL[r.category], chapter: Math.max(first.get(r.source) ?? 1, first.get(r.target) ?? 1), color: "var(--ink-2)" });
    for (const e of board.events) items.push({ key: e.id, kind: "事件", label: e.title, sub: e.summary, chapter: e.chapter, color: idx.lineColor.get(e.plotlines[0]) ?? "var(--ink-3)" });
    for (const f of board.foreshadowings) items.push({ key: f.id, kind: "伏笔", label: f.title, sub: "埋下：" + f.plant.detail, chapter: f.plant.chapter, color: "var(--accent)" });
    for (const s of board.settings) items.push({ key: s.id, kind: "设定", label: s.name, sub: s.description, chapter: s.chapters.length ? Math.min(...s.chapters) : 1, color: "var(--ok)" });
    // 同一章里按顺序错开出现
    const byChapter = new Map<number, Found[]>();
    for (const it of items) byChapter.set(it.chapter, [...(byChapter.get(it.chapter) ?? []), it]);
    const timed: (Found & { at: number })[] = [];
    for (const [ch, list] of byChapter) {
      list.forEach((it, j) => timed.push({ ...it, at: INTRO + (ch - 1) * PER_CHAPTER + ((j + 1) / (list.length + 1)) * PER_CHAPTER }));
    }
    return timed.sort((a, b) => a.at - b.at);
  }, [board, idx, n]);

  const stage = t < extractEnd ? 0 : Math.min(1 + Math.floor((t - extractEnd) / PHASE), 4);
  const chapter = Math.min(Math.max(Math.floor((t - INTRO) / PER_CHAPTER) + 1, 1), n);
  const reading = t >= INTRO && t < extractEnd;
  const done = t >= extractEnd + PHASE * 4;
  const seen = found.filter((f) => f.at <= t);
  const feed = seen.slice(-7).reverse();
  const count = (k: Found["kind"]) => seen.filter((f) => f.kind === k).length;
  const ch = board.chapters[chapter - 1];
  const typed = ch ? Math.floor(Math.min(((t - INTRO - (chapter - 1) * PER_CHAPTER) / PER_CHAPTER) * 1.4, 1) * ch.summary.length) : 0;

  const phaseLines = useMemo(() => {
    const aliases = idx.cast.filter((c) => c.aliases.length).slice(0, 4).map((c) => `${c.aliases.slice(0, 3).join(" / ")}  →  ${c.name}`);
    const acts = board.overview.acts.map((a) => `${a.title}（${a.start}–${a.end}）`);
    const pairs = board.foreshadowings.filter((f) => f.payoffs.length).slice(0, 4).map((f) => `${f.title}：第 ${f.plant.chapter} 章埋 → 第 ${f.payoffs[0].chapter} 章收`);
    const evidence = [...board.characters, ...board.relationships, ...board.events, ...board.foreshadowings].reduce((s, c) => s + c.evidence.length, 0);
    return [
      [],
      ["合并别名，确定主次", ...(aliases.length ? aliases : idx.cast.slice(0, 4).map((c) => c.name))],
      [`分为 ${board.overview.acts.length} 幕：`, acts.join(" · "), `${board.plotlines.length} 条剧情线 · ${board.events.length} 个事件节拍`],
      ["关系去重，伏笔埋收配对", ...pairs],
      [`${evidence} 条原文引句逐一核对`, "人物名映射为编号，单事务发布", "完成"],
    ];
  }, [board, idx]);
  const phaseT = stage > 0 ? (t - extractEnd - (stage - 1) * PHASE) / PHASE : 0;

  return (
    <div className="replay" role="dialog" aria-modal aria-label="拆解回放">
      <header className="rp-head">
        <div><div className="eyebrow">拆解回放</div><b>《{board.book.title}》是怎样被读懂的</b></div>
        <span className="spacer" />
        <button className="btn glass sm" onClick={onClose}>跳过 <kbd>Esc</kbd></button>
      </header>
      <ol className="rp-stages">
        {STAGES.map((s, i) => <li key={s} className={i < stage || done ? "done" : i === stage ? "on" : ""}><i>{i < stage || done ? "✓" : i + 1}</i>{s}</li>)}
      </ol>

      <div className="rp-body">
        <section className="rp-reading">
          {stage === 0 ? (
            <>
              <div className="rp-chapter" key={chapter}><span>第 {reading ? chapter : 1} 章</span><b>{ch?.title}</b></div>
              <p className="rp-typed">{reading ? ch?.summary.slice(0, typed) : "准备阅读全文……"}<i className="rp-caret" /></p>
            </>
          ) : (
            <div className="rp-phase" key={stage}>
              <div className="rp-chapter"><span>{done ? "完成" : `第 ${stage + 1} 步`}</span><b>{done ? "图谱已生成" : STAGES[stage]}</b></div>
              <ul>
                {phaseLines[stage].map((line, i) => (
                  <li key={i} style={{ opacity: phaseT * 4 > i || done ? 1 : 0, transform: phaseT * 4 > i || done ? "none" : "translateY(8px)" }}>{line}</li>
                ))}
              </ul>
            </div>
          )}
          <div className="rp-cells">
            {board.chapters.map((c) => (
              <i key={c.index} className={stage > 0 || c.index < chapter ? "done" : c.index === chapter && reading ? "now" : ""} style={{ ["--h" as string]: `${20 + c.tension * 0.4}px` }} title={`第 ${c.index} 章 · 张力 ${c.tension}`} />
            ))}
          </div>
        </section>

        <section className="rp-feed" aria-live="polite">
          <div className="rp-feed-head">新发现</div>
          <ul>
            {feed.map((f) => (
              <li key={f.key}>
                {f.seal ? <Seal name={f.seal.name} role={f.seal.role} size={30} /> : <span className="rp-kind" style={{ ["--c" as string]: f.color }}>{f.kind[0]}</span>}
                <span><b>{f.label}</b><small>{f.kind} · {f.sub}</small></span>
                <em>第 {f.chapter} 章</em>
              </li>
            ))}
          </ul>
        </section>
      </div>

      <footer className="rp-counts">
        {(["人物", "关系", "事件", "伏笔", "设定"] as const).map((k) => <div key={k}><b>{count(k)}</b><span>{k}</span></div>)}
      </footer>
      <div className="rp-bar"><i style={{ width: `${Math.min(t / total, 1) * 100}%` }} /></div>
    </div>
  );
}
