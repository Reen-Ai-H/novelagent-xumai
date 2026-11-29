import { useEffect, useMemo, useRef, useState } from "react";
import type { Card } from "../api";
import { BEAT_LABEL, FORE_STATUS, KIND_LABEL, PLOT_TYPE, RELATION_LABEL, ROLE_LABEL, SETTING_LABEL } from "../lib";
import { Seal, useBoard } from "../ui";

/**
 * 搜索面板（⌘K / Ctrl+K / 「/」）：一处搜遍人物、关系、剧情线、事件、伏笔、设定与章节，
 * 回车直接打开。空查询时给出常用跳转，方向键上下选。
 */
type Item =
  | { type: "card"; card: Card; title: string; sub: string; chapter?: number; score: number }
  | { type: "chapter"; index: number; title: string; sub: string; score: number }
  | { type: "tab"; tab: string; title: string; sub: string; score: number };

const GLYPH: Record<string, string> = { relationship: "关", plotline: "线", event: "事", foreshadowing: "伏", setting: "设" };

export function Palette({ tabs, onClose, go }: { tabs: readonly (readonly [string, string])[]; onClose: () => void; go: (tab: string) => void }) {
  const { board, idx, open, read } = useBoard();
  const [query, setQuery] = useState("");
  const [at, setAt] = useState(0);
  const list = useRef<HTMLUListElement>(null);

  const all = useMemo(() => {
    const items: Item[] = [];
    const add = (card: Card, title: string, sub: string, text: string, chapter?: number) =>
      items.push({ type: "card", card, title, sub, chapter, score: 0, ...{ text } } as Item);
    for (const c of idx.cast) add(c, c.name, `${ROLE_LABEL[c.role]}${c.identity ? " · " + c.identity : ""}`, [c.name, ...c.aliases, c.identity, c.summary, c.faction, ...c.personality].join(" "));
    for (const r of board.relationships) add(r, `${idx.name(r.source)} — ${idx.name(r.target)}`, r.label || RELATION_LABEL[r.category], [idx.name(r.source), idx.name(r.target), r.label, r.description].join(" "));
    for (const p of board.plotlines) add(p, p.title, `${PLOT_TYPE[p.type]} · ${p.summary}`, [p.title, p.summary, p.question].join(" "));
    for (const e of board.events) add(e, e.title, `${BEAT_LABEL[e.beat]} · ${e.summary}`, [e.title, e.summary].join(" "), e.chapter);
    for (const f of board.foreshadowings) add(f, f.title, `${FORE_STATUS[f.status]} · ${f.description}`, [f.title, f.description, f.plant.detail].join(" "), f.plant.chapter);
    for (const s of board.settings) add(s, s.name, `${SETTING_LABEL[s.category]} · ${s.description}`, [s.name, s.description].join(" "));
    for (const c of board.chapters) items.push({ type: "chapter", index: c.index, title: c.title, sub: c.summary, score: 0, ...{ text: `${c.index} ${c.title} ${c.summary}` } } as Item);
    return items as (Item & { text: string })[];
  }, [board, idx]);

  const results = useMemo<Item[]>(() => {
    const q = query.trim().toLowerCase();
    if (!q) {
      return [
        ...tabs.map(([tab, label]) => ({ type: "tab" as const, tab, title: `前往「${label}」`, sub: "", score: 0 })),
        ...all.filter((i) => i.type === "card" && i.card.kind === "character").slice(0, 5),
      ];
    }
    const terms = q.split(/\s+/);
    return all
      .map((item) => {
        const title = item.title.toLowerCase(), text = item.text.toLowerCase();
        if (!terms.every((t) => text.includes(t))) return null;
        const score = terms.reduce((s, t) => s + (title === t ? 100 : title.startsWith(t) ? 60 : title.includes(t) ? 30 : 5), 0)
          + (item.type === "card" && item.card.kind === "character" ? 40 : 0);
        return { ...item, score };
      })
      .filter((i): i is Item & { text: string } => !!i)
      .sort((a, b) => b.score - a.score)
      .slice(0, 40);
  }, [query, all, tabs]);

  useEffect(() => setAt(0), [query]);
  useEffect(() => {
    list.current?.querySelector<HTMLElement>(`[data-i="${at}"]`)?.scrollIntoView({ block: "nearest" });
  }, [at]);

  const choose = (item: Item | undefined) => {
    if (!item) return;
    onClose();
    if (item.type === "card") open(item.card);
    else if (item.type === "chapter") read(item.index);
    else go(item.tab);
  };

  return (
    <div className="scrim palette-scrim" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="palette" role="dialog" aria-modal aria-label="搜索">
        <div className="palette-input">
          <span aria-hidden>⌕</span>
          <input
            autoFocus value={query} placeholder="搜人物、事件、伏笔、设定、章节……"
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") { e.preventDefault(); setAt((a) => Math.min(a + 1, results.length - 1)); }
              else if (e.key === "ArrowUp") { e.preventDefault(); setAt((a) => Math.max(a - 1, 0)); }
              else if (e.key === "Enter") { e.preventDefault(); choose(results[at]); }
              else if (e.key === "Escape") onClose();
            }}
          />
          <kbd>Esc</kbd>
        </div>
        <ul className="palette-list" ref={list}>
          {results.map((item, i) => (
            <li key={item.type === "card" ? item.card.id : item.type === "chapter" ? `ch${item.index}` : `tab${item.tab}`}>
              <button data-i={i} className={i === at ? "on" : ""} onMouseMove={() => setAt(i)} onClick={() => choose(item)}>
                {item.type === "card" && item.card.kind === "character"
                  ? <Seal name={item.card.name} role={item.card.role} size={30} />
                  : <span className={`palette-glyph ${item.type === "card" ? item.card.kind : item.type}`}>
                      {item.type === "card" ? GLYPH[item.card.kind] : item.type === "chapter" ? item.index : "→"}
                    </span>}
                <span className="palette-main">
                  <b>{item.title}</b>
                  {item.sub && <small>{item.sub}</small>}
                </span>
                <span className="palette-meta">
                  {item.type === "card" ? KIND_LABEL[item.card.kind] : item.type === "chapter" ? "章节" : "视图"}
                  {item.type === "card" && item.chapter ? ` · 第 ${item.chapter} 章` : ""}
                </span>
              </button>
            </li>
          ))}
          {!results.length && <li className="palette-empty">没有找到「{query}」。试试人名、别名或事件里的一个词。</li>}
        </ul>
        <footer className="palette-foot"><span><kbd>↑</kbd><kbd>↓</kbd> 选择</span><span><kbd>Enter</kbd> 打开</span><span className="spacer" /><span>共 {all.length} 张卡片与章节</span></footer>
      </div>
    </div>
  );
}
