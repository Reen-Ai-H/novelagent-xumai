import { useMemo, useState } from "react";
import type { Character, Foreshadowing, Role, Setting } from "../api";
import {
  BEAT_LABEL, FORE_STATUS, PLOT_STATUS, PLOT_TYPE, ROLE_LABEL, ROLE_ORDER, SETTING_LABEL, charColor, formatWords,
} from "../lib";
import { Ch, Empty, Seal, Tag, useBoard } from "../ui";
import { RelationGraph } from "./RelationGraph";
import { StoryMap } from "./StoryMap";

function Section({ title, hint, action, children }: {
  title: string; hint?: string; action?: React.ReactNode; children: React.ReactNode;
}) {
  return (
    <section className="section">
      <header className="section-head">
        <h3>{title}</h3>
        {hint && <span className="section-hint">{hint}</span>}
        <span className="spacer" />
        {action}
      </header>
      {children}
    </section>
  );
}

// ---------- 总览：一眼观尽 ----------
export function OverviewView({ go }: { go: (tab: string) => void }) {
  const { board, idx, open } = useBoard();
  const o = board.overview;
  const leads = idx.cast.slice(0, 6);
  return (
    <>
      <section className="lede">
        <div className="lede-main">
          <div className="eyebrow">故事梗概</div>
          <p className="synopsis">{o.synopsis || "还没有梗概。"}</p>
        </div>
        <dl className="lede-side">
          {o.genres.length > 0 && <div><dt>题材</dt><dd className="tags">{o.genres.map((g) => <Tag key={g}>{g}</Tag>)}</dd></div>}
          {o.themes.length > 0 && <div><dt>主题</dt><dd className="tags">{o.themes.map((g) => <Tag key={g} tone="muted">{g}</Tag>)}</dd></div>}
          {o.style && <div><dt>写法</dt><dd>{o.style}</dd></div>}
        </dl>
      </section>

      <Section title="故事脉络" hint="横轴是章节。竖着看一列，就是这一章发生的全部；点任意一处查看详情。">
        <div className="card pad"><StoryMap /></div>
        {o.acts.length > 0 && (
          <div className="acts">
            {o.acts.map((a, i) => (
              <div key={i} className="act">
                <div className="act-range">第 {a.start}–{a.end} 章</div>
                <b>{a.title}</b>
                <p>{a.summary}</p>
              </div>
            ))}
          </div>
        )}
      </Section>

      <div className="split">
        <Section title="主要人物" action={<button className="btn text" onClick={() => go("characters")}>全部 {board.characters.length} 人 →</button>}>
          <div className="lead-list">
            {leads.map((c) => (
              <button key={c.id} className="lead" onClick={() => open(c)}>
                <Seal name={c.name} role={c.role} size={46} />
                <span>
                  <b>{c.name}</b><em>{c.identity || ROLE_LABEL[c.role]}</em>
                  <small>{c.summary}</small>
                </span>
              </button>
            ))}
          </div>
        </Section>
        <Section title="人物关系" action={<button className="btn text" onClick={() => go("relations")}>展开关系图 →</button>}>
          <div className="card"><RelationGraph height={leads.length * 76 + 4} compact /></div>
        </Section>
      </div>
    </>
  );
}

// ---------- 人物 ----------
export function CharacterCard({ c }: { c: Character }) {
  const { board, idx, open } = useBoard();
  const total = board.chapters.length;
  return (
    <button className="char-card" onClick={() => open(c)} style={{ ["--hue" as string]: charColor(c.name, c.role) }}>
      <span className="cc-ghost" aria-hidden>{idx.glyph.get(c.name)}</span>
      <div className="cc-head">
        <Seal name={c.name} role={c.role} size={52} />
        <div>
          <b>{c.name}</b>
          <em>{ROLE_LABEL[c.role]}{c.identity && ` · ${c.identity}`}</em>
        </div>
        {c.user_edited && <span className="edited" title="已手动修改">✎</span>}
      </div>
      <p>{c.summary || c.arc || "还没有人物印象。"}</p>
      <div className="tags">{c.personality.slice(0, 4).map((t) => <Tag key={t}>{t}</Tag>)}</div>
      <div className="cc-presence" aria-label={`出场 ${c.chapters.length} 章`}>
        {Array.from({ length: total }, (_, i) => <i key={i} className={c.chapters.includes(i + 1) ? "on" : ""} />)}
      </div>
    </button>
  );
}

export function CharactersView() {
  const { board, idx, create } = useBoard();
  const [role, setRole] = useState<Role | "all">("all");
  const roles = ROLE_ORDER.filter((r) => board.characters.some((c) => c.role === r));
  const list = idx.cast.filter((c) => role === "all" || c.role === role);
  return (
    <Section
      title={`人物 · ${board.characters.length}`}
      action={<button className="btn primary sm" onClick={() => create("character")}>＋ 新建人物</button>}
    >
      <div className="filters">
        <button className={`chip ${role === "all" ? "on" : ""}`} onClick={() => setRole("all")}>全部</button>
        {roles.map((r) => (
          <button key={r} className={`chip ${role === r ? "on" : ""}`} onClick={() => setRole(r)}>
            {ROLE_LABEL[r]} {board.characters.filter((c) => c.role === r).length}
          </button>
        ))}
      </div>
      {list.length ? <div className="char-grid">{list.map((c) => <CharacterCard key={c.id} c={c} />)}</div>
        : <Empty title="还没有人物" hint="拆解完成后会自动出现，也可以手动新建。" />}
    </Section>
  );
}

// ---------- 关系 ----------
export function RelationsView() {
  const { board } = useBoard();
  return (
    <Section title={`人物关系 · ${board.relationships.length}`}>
      <div className="card"><RelationGraph height={620} /></div>
    </Section>
  );
}

// ---------- 剧情 ----------
export function PlotView() {
  const { board, idx, open, create } = useBoard();
  const loose = board.events.filter((e) => !e.plotlines.some((id) => idx.lineColor.has(id)));
  const EventRow = ({ id }: { id: string }) => {
    const e = board.events.find((x) => x.id === id)!;
    return (
      <li>
        <button className="ev" onClick={() => open(e)}>
          <Ch n={e.chapter} />
          <span className={`beat ${e.beat}`}>{BEAT_LABEL[e.beat]}</span>
          <span className="ev-main"><b>{e.title}</b><small>{e.summary}</small></span>
          <span className="ev-cast">{e.characters.slice(0, 4).map(idx.name).join(" · ")}</span>
        </button>
      </li>
    );
  };
  return (
    <Section
      title={`剧情线 · ${board.plotlines.length}`}
      hint={`共 ${board.events.length} 个事件`}
      action={<><button className="btn ghost sm" onClick={() => create("event")}>＋ 事件</button><button className="btn primary sm" onClick={() => create("plotline")}>＋ 剧情线</button></>}
    >
      {board.plotlines.map((p) => {
        const events = board.events.filter((e) => e.plotlines.includes(p.id)).sort((a, b) => a.chapter - b.chapter);
        return (
          <article key={p.id} className="plot" style={{ ["--plot" as string]: idx.lineColor.get(p.id) }}>
            <header>
              <button className="plot-title" onClick={() => open(p)}>{p.title}</button>
              <Tag>{PLOT_TYPE[p.type]}</Tag><Tag tone={p.status === "resolved" ? "ok" : "muted"}>{PLOT_STATUS[p.status]}</Tag>
              <span className="spacer" />
              <span className="muted">{events.length ? `第 ${events[0].chapter}–${events[events.length - 1].chapter} 章` : "暂无事件"}</span>
            </header>
            <p>{p.summary}</p>
            {p.question && <p className="question">悬念　{p.question}</p>}
            <ol className="events">{events.map((e) => <EventRow key={e.id} id={e.id} />)}</ol>
            <button className="btn text sm" onClick={() => create("event", { plotlines: [p.id] })}>＋ 在这条线上添加事件</button>
          </article>
        );
      })}
      {loose.length > 0 && (
        <article className="plot" style={{ ["--plot" as string]: "var(--ink-3)" }}>
          <header><span className="plot-title">未归入剧情线的事件</span></header>
          <ol className="events">{loose.map((e) => <EventRow key={e.id} id={e.id} />)}</ol>
        </article>
      )}
      {!board.plotlines.length && !loose.length && <Empty title="还没有剧情线" />}
    </Section>
  );
}

// ---------- 伏笔 ----------
export function ForeshadowView() {
  const { board, idx, open, create, read } = useBoard();
  const [status, setStatus] = useState<Foreshadowing["status"] | "all">("all");
  const list = board.foreshadowings.filter((f) => status === "all" || f.status === status);
  const count = (s: Foreshadowing["status"]) => board.foreshadowings.filter((f) => f.status === s).length;
  return (
    <Section title={`伏笔 · ${board.foreshadowings.length}`} action={<button className="btn primary sm" onClick={() => create("foreshadowing")}>＋ 新建伏笔</button>}>
      <div className="filters">
        <button className={`chip ${status === "all" ? "on" : ""}`} onClick={() => setStatus("all")}>全部</button>
        {(["open", "partial", "resolved"] as const).map((s) => (
          <button key={s} className={`chip ${status === s ? "on" : ""}`} onClick={() => setStatus(s)}>{FORE_STATUS[s]} {count(s)}</button>
        ))}
      </div>
      {list.map((f) => (
        <article key={f.id} className="fore">
          <header>
            <button className="plot-title" onClick={() => open(f)}>{f.title}</button>
            <Tag tone={f.status === "resolved" ? "ok" : f.status === "open" ? "accent" : "muted"}>{FORE_STATUS[f.status]}</Tag>
            <span className="spacer" />
            <span className="muted">{f.characters.map(idx.name).join(" · ")}</span>
          </header>
          {f.description && <p>{f.description}</p>}
          <div className="fore-track">
            <div className="fore-point plant"><Ch n={f.plant.chapter} onClick={() => read(f.plant.chapter)} /><b>埋</b><span>{f.plant.detail}</span></div>
            {f.payoffs.map((p, i) => (
              <div key={i} className="fore-point"><Ch n={p.chapter} onClick={() => read(p.chapter)} /><b>收</b><span>{p.detail}</span></div>
            ))}
            {f.status !== "resolved" && <div className="fore-point pending"><span className="ch">……</span><b>待</b><span>{f.payoffs.length ? "尚未完全回收" : "截至目前还没有回应"}</span></div>}
          </div>
        </article>
      ))}
      {!list.length && <Empty title="这里还没有伏笔" />}
    </Section>
  );
}

// ---------- 设定 ----------
export function SettingsView() {
  const { board, open, create } = useBoard();
  const groups = useMemo(() => {
    const map = new Map<Setting["category"], Setting[]>();
    for (const s of board.settings) map.set(s.category, [...(map.get(s.category) ?? []), s]);
    return [...map.entries()];
  }, [board.settings]);
  return (
    <Section title={`设定 · ${board.settings.length}`} action={<button className="btn primary sm" onClick={() => create("setting")}>＋ 新建设定</button>}>
      {groups.map(([category, items]) => (
        <div key={category} className="setting-group">
          <h4>{SETTING_LABEL[category]}</h4>
          <div className="setting-grid">
            {items.map((s) => (
              <button key={s.id} className="setting" onClick={() => open(s)}>
                <b>{s.name}</b>
                <p>{s.description}</p>
                {s.chapters.length > 0 && <small>见于第 {s.chapters.slice(0, 6).join("、")}{s.chapters.length > 6 ? " 等" : ""} 章</small>}
              </button>
            ))}
          </div>
        </div>
      ))}
      {!groups.length && <Empty title="还没有设定" hint="地点、势力、重要物件和世界规则会整理在这里。" />}
    </Section>
  );
}

// ---------- 章节 ----------
export function ChaptersView() {
  const { board, idx, read } = useBoard();
  return (
    <Section title={`章节 · ${board.chapters.length}`} hint={formatWords(board.book.word_count)}>
      <ol className="chapter-list">
        {board.chapters.map((c) => (
          <li key={c.index}>
            <button onClick={() => read(c.index)}>
              <span className="cl-index">{String(c.index).padStart(2, "0")}</span>
              <span className="cl-main">
                <b>{c.title}</b>
                <small>{c.summary || "尚未拆解"}</small>
                <span className="cl-cast">{c.characters.slice(0, 8).map((id) => idx.byId.get(id)).filter(Boolean).map((ch) => <Seal key={ch!.id} name={ch!.name} role={ch!.role} size={22} />)}</span>
              </span>
              <span className="cl-meta">
                <span className="tension" title={`张力 ${c.tension}`}><i style={{ width: `${c.tension}%` }} /></span>
                <small>{formatWords(c.words)}{c.pov && ` · ${c.pov}视角`}</small>
              </span>
            </button>
          </li>
        ))}
      </ol>
    </Section>
  );
}
