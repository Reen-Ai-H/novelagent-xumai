import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { api, STATIC_DEMO, type RuntimeInfo } from "../api";
import { CountUp } from "../board/Hero";
import { cnNum, demo, demoStats, DEMO_ID, hanzi } from "../landing/data";
import { GlyphField } from "../landing/GlyphField";
import { SCENES } from "../landing/scenes";
import { ROLE_LABEL } from "../lib";
import { Seal, Tag } from "../ui";
import { ImportDialog, Shelf } from "./Library";
import "../landing.css";

const STEPS = [
  {
    no: "壹", key: "读", title: "逐回读完，一字不落",
    body: "大模型逐章阅读全文：这一回写了什么、谁出场、张力几何，都先记在案头。读过的章节会缓存，中断后续跑，不重复计费。",
    fact: `${demoStats.chapters} 回 · ${(demoStats.words / 10000).toFixed(1)} 万字`,
    hint: "滚动，看它一回一回读下去",
  },
  {
    no: "贰", key: "人", title: "人物，从字里行间浮现",
    body: "别名自动合并，「林妹妹」「颦儿」都是林黛玉。每颗星由这个人物的名字和印象聚成：星越大越重要，线越粗越亲近。",
    fact: `${demoStats.characters} 位人物 · ${demoStats.relationships} 段关系`,
    hint: "把指针移到一颗星上",
  },
  {
    no: "叁", key: "脉", title: "整本书的起伏，是一座山",
    body: `山脊就是逐回的张力曲线，金点是转折，红点是高潮。月亮悬在全书最紧的一回——第${cnNum(demoStats.peak)}回。`,
    fact: `${demo.acts.length} 幕结构 · ${demoStats.plotlines} 条剧情线 · ${demoStats.events} 个事件`,
    hint: "沿着山脊移动指针，看每一回",
  },
  {
    no: "肆", key: "伏", title: "伏笔千里，回收有据",
    body: "每一处伏笔，从埋下的那一回拉起一道弧，落在回收的那一回。还没收的，弧线伸向书外——那是续读的悬念。",
    fact: (() => {
      const open = demo.foreshadowings.filter((f) => f.status === "open").length;
      return `${demoStats.foreshadowings} 处伏笔 · ${open} 处仍悬而未决`;
    })(),
    hint: "指向一道弧，看它埋在哪、收在哪",
  },
];

const PIPELINE = [
  ["逐章阅读", "每章一次调用，并发进行", "概要、张力、人物笔记、事件、关系、伏笔、设定"],
  ["整理人物", "全书一次", "合并别名，定主次，写人物弧光"],
  ["梳理剧情", "全书一次", "分幕、剧情线、事件节拍"],
  ["连接线索", "全书一次", "关系去重，伏笔埋收配对"],
  ["生成图谱", "不调用模型", "原文校验证据，一次性发布"],
] as const;

/** 首页：一段由真实拆解数据驱动的滚动叙事，最后落到书架。 */
export function Landing() {
  const canvas = useRef<HTMLCanvasElement>(null);
  const field = useRef<GlyphField | null>(null);
  const steps = useRef<(HTMLElement | null)[]>([]);
  const [active, setActive] = useState(0);
  const [solid, setSolid] = useState(false);
  const [past, setPast] = useState(false);
  const [importing, setImporting] = useState(false);
  const [runtime, setRuntime] = useState<RuntimeInfo | null>(null);

  useEffect(() => { if (!STATIC_DEMO) api.runtime().then(setRuntime).catch(() => {}); }, []);

  useEffect(() => {
    const el = canvas.current;
    if (!el) return;
    const mobile = window.innerWidth < 820;
    const pool = hanzi(demo.synopsis + demo.chapters.map((c) => c.summary).join("") + demo.characters.map((c) => c.name + c.summary).join(""));
    const extra = demo.characters.flatMap((c) => hanzi(c.name + c.identity + c.summary + c.personality.join("")))
      .concat(demo.chapters.flatMap((c) => hanzi(c.title)));
    const f = new GlyphField(el, pool.concat(extra), SCENES, mobile ? 760 : 1500);
    field.current = f;
    void f.start();

    let frame = 0;
    const measure = () => {
      frame = 0;
      const vh = window.innerHeight;
      let p = 0;
      const local: number[] = [0];
      steps.current.forEach((s) => {
        if (!s) return;
        const r = s.getBoundingClientRect();
        p += Math.min(Math.max((vh * 0.85 - r.top) / (vh * 0.7), 0), 1);
        local.push(Math.min(Math.max((vh * 0.55 - r.top) / (r.height * 0.85), 0), 1));
      });
      f.setProgress(p, local);
      setActive(Math.round(p));
      setSolid(window.scrollY > 40);
      const last = steps.current[steps.current.length - 1];
      const lastBottom = last ? last.getBoundingClientRect().bottom : vh;
      f.setVisible(lastBottom > 0 && !document.hidden);
      el.style.opacity = String(Math.min(Math.max(lastBottom / (vh * 0.55), 0), 1));
      setPast(lastBottom < vh * 0.3);
    };
    const onScroll = () => { if (!frame) frame = requestAnimationFrame(measure); };
    const onResize = () => { f.resize(); measure(); };
    const onMove = (e: PointerEvent) => {
      const r = el.getBoundingClientRect();
      f.pointer = { x: e.clientX - r.left, y: e.clientY - r.top, active: e.pointerType !== "touch" || e.pressure > 0 };
    };
    const onLeave = () => { f.pointer = { ...f.pointer, active: false }; };
    const onVis = () => measure();
    measure();
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onResize);
    window.addEventListener("pointermove", onMove, { passive: true });
    document.addEventListener("pointerleave", onLeave);
    document.addEventListener("visibilitychange", onVis);
    return () => {
      f.stop();
      cancelAnimationFrame(frame);
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onResize);
      window.removeEventListener("pointermove", onMove);
      document.removeEventListener("pointerleave", onLeave);
      document.removeEventListener("visibilitychange", onVis);
    };
  }, []);

  const jump = (i: number) => {
    const target = i === 0 ? 0 : (steps.current[i - 1]?.offsetTop ?? 0) + window.innerHeight * 0.05;
    window.scrollTo({ top: target, behavior: "smooth" });
  };
  const toId = (id: string) => document.getElementById(id)?.scrollIntoView({ behavior: "smooth" });

  return (
    <div className="landing">
      <canvas ref={canvas} className="ld-canvas" aria-hidden />
      <div className="ld-vignette" aria-hidden />

      <header className={`ld-top ${solid ? "solid" : ""}`}>
        <div className="ld-wrap">
          <Link to="/" className="brand"><i className="brand-mark" />叙脉</Link>
          <nav className="ld-nav">
            <button onClick={() => jump(1)}>怎么拆</button>
            <button onClick={() => toId("edit")}>改卡片</button>
            <button onClick={() => toId("how")}>原理</button>
            <button onClick={() => toId("shelf")}>书架</button>
          </nav>
          <span className="spacer" />
          {runtime?.ready && <span className="runtime" title="当前用于拆解的模型"><i />{runtime.model}</span>}
          {STATIC_DEMO && <span className="runtime demo"><i />在线演示</span>}
          <Link className="btn glass sm" to={`/book/${DEMO_ID}`}>打开示例</Link>
          <button className="btn primary sm" onClick={() => setImporting(true)}>导入一本书</button>
        </div>
      </header>

      <nav className={`ld-rail ${past ? "gone" : ""}`} aria-label="章节导航">
        {["开卷", ...STEPS.map((s) => s.key)].map((label, i) => (
          <button key={label} className={active === i ? "on" : ""} onClick={() => jump(i)} aria-label={`跳到「${label}」`}>
            <i /><span>{label}</span>
          </button>
        ))}
      </nav>

      <section className="ld-hero">
        <div className="ld-wrap">
          <div className="ld-eyebrow"><span>叙脉</span>AI 拆书 · 为写作者与读书人</div>
          <h1 aria-label="把一本小说看透">
            <span className="l1">{[..."把一本小说"].map((c, i) => <i key={i} style={{ animationDelay: `${0.3 + i * 0.07}s` }}>{c}</i>)}</span>
            <span className="l2">{[..."看透"].map((c, i) => <i key={i} style={{ animationDelay: `${0.75 + i * 0.12}s` }}>{c}</i>)}</span>
          </h1>
          <p className="ld-sub">放进一本书。几分钟后，它的人物、关系、剧情线与伏笔，摊开在一张图上——每一张卡片，都由你来改。</p>
          <div className="ld-cta">
            <button className="btn primary lg" onClick={() => jump(1)}>看《红楼梦》怎样被拆开<span className="arrow">↓</span></button>
            <Link className="btn glass lg" to={`/book/${DEMO_ID}`}>直接打开示例</Link>
          </div>
          <dl className="ld-proof">
            {[[demoStats.characters, "位人物"], [demoStats.relationships, "段关系"], [demoStats.events, "个事件"], [demoStats.foreshadowings, "处伏笔"]].map(([n, l]) => (
              <div key={l}><dt><CountUp value={n as number} duration={1600} /></dt><dd>{l}</dd></div>
            ))}
            <div className="note">出自《红楼梦》前十八回的一次真实拆解</div>
          </dl>
        </div>
        <div className="ld-scroll" aria-hidden><i />向下滚动</div>
        <p className="ld-credit">漂浮的每一个字，都取自这次拆解写下的梗概与人物印象。把指针移过去试试。</p>
      </section>

      {STEPS.map((s, i) => (
        <section key={s.key} className="ld-step" ref={(el) => (steps.current[i] = el)} data-on={active === i + 1}>
          <div className="ld-wrap">
            <div className="ld-caption">
              <div className="ld-no"><b>{s.no}</b><span>{s.key}</span></div>
              <h2>{s.title}</h2>
              <p>{s.body}</p>
              <div className="ld-fact">{s.fact}</div>
              <div className="ld-hint">{s.hint}</div>
            </div>
          </div>
        </section>
      ))}

      <section className="ld-panel" id="edit">
        <div className="ld-wrap ld-edit">
          <div className="ld-copy">
            <div className="ld-kicker">伍 · 改</div>
            <h2>AI 先读完，<br />你来定稿</h2>
            <p>拆出来的每一张卡片——人物、关系、剧情线、事件、伏笔、设定——点开就能改。改过的卡会被记住，之后整本重新拆解，也绝不覆盖你的手笔。</p>
            <ul className="ld-points">
              <li><b>原文印证</b>每条关键判断都附原文引句，引句必须真的出现在那一章，否则丢弃。</li>
              <li><b>你的修改优先</b>手动改过或新建的卡片，任何自动流程都不会覆盖。</li>
              <li><b>可以随时离开</b>拆解在后台进行，关掉页面回来，进度还在。</li>
            </ul>
          </div>
          <EditDemo />
        </div>
      </section>

      <section className="ld-panel alt" id="how">
        <div className="ld-wrap">
          <div className="ld-kicker center">陆 · 原理</div>
          <h2 className="center">五步，从一摞字到一张图</h2>
          <p className="center ld-lead">模型只负责如实读懂、如实记录；输出一律当作不可信，逐条校验后才上图。</p>
          <ol className="ld-pipe">
            {PIPELINE.map(([name, calls, out], i) => (
              <li key={name} style={{ ["--i" as string]: i }}>
                <span className="dot">{cnNum(i + 1)}</span>
                <b>{name}</b>
                <small>{calls}</small>
                <p>{out}</p>
              </li>
            ))}
          </ol>
          <div className="ld-formats">
            <span>支持导入</span>
            {["TXT", "Word · DOCX", "PDF", "EPUB", "Markdown"].map((f) => <Tag key={f} tone="muted">{f}</Tag>)}
            <span className="sep" />
            <span>模型可切换</span>
            {["OpenAI", "DeepSeek", "Codex"].map((f) => <Tag key={f} tone="muted">{f}</Tag>)}
          </div>
        </div>
      </section>

      <section className="ld-panel shelf-panel" id="shelf">
        <div className="ld-wrap">
          <div className="ld-shelf-head">
            <div>
              <div className="ld-kicker">柒 · 书架</div>
              <h2>从一本书开始</h2>
            </div>
            <span className="spacer" />
            <button className="btn primary lg" onClick={() => setImporting(true)}>＋ 导入一本书</button>
          </div>
          <Shelf onImport={() => setImporting(true)} />
        </div>
      </section>

      <footer className="ld-foot">
        <div className="ld-wrap">
          <span className="brand"><i className="brand-mark" />叙脉</span>
          <span>把一本小说看透</span>
          <span className="spacer" />
          <small>示例：《红楼梦》前十八回 · 曹雪芹 · 拆解结果可在示例作品里逐张查看与修改</small>
        </div>
      </footer>

      {importing && <ImportDialog onClose={() => setImporting(false)} />}
    </div>
  );
}

/** 一张可以当场改的人物卡：演示「AI 写的」与「你改的」之间的区别。 */
function EditDemo() {
  const c = demo.characters.find((x) => x.id === "c_daiyu") ?? demo.characters[0];
  const [editing, setEditing] = useState(false);
  const [summary, setSummary] = useState(c.summary);
  const [tilt, setTilt] = useState({ x: 0, y: 0 });
  const edited = summary.trim() !== c.summary;
  const card = useRef<HTMLDivElement>(null);
  const quote = c.evidence?.[0];
  return (
    <div
      className="ld-card-stage"
      onPointerMove={(e) => {
        if (e.pointerType === "touch" || !card.current) return;
        const r = card.current.getBoundingClientRect();
        setTilt({ x: ((e.clientY - r.top) / r.height - 0.5) * -8, y: ((e.clientX - r.left) / r.width - 0.5) * 10 });
      }}
      onPointerLeave={() => setTilt({ x: 0, y: 0 })}
    >
      <div ref={card} className={`ld-card ${edited ? "edited" : ""}`} style={{ transform: `perspective(900px) rotateX(${tilt.x}deg) rotateY(${tilt.y}deg)` }}>
        <span className="ld-card-ghost" aria-hidden>{c.name.slice(-2, -1)}</span>
        <header>
          <Seal name={c.name} role={c.role} size={58} />
          <div>
            <b>{c.name}</b>
            <em>{ROLE_LABEL[c.role]} · {c.identity}</em>
          </div>
          <span className={`ld-origin ${edited ? "user" : ""}`}>{edited ? "✎ 你改过" : "AI 拆解"}</span>
        </header>
        <label className="ld-field">
          <span>一句话印象</span>
          {editing
            ? <textarea autoFocus value={summary} onChange={(e) => setSummary(e.target.value)} rows={3} />
            : <p onClick={() => setEditing(true)}>{summary}</p>}
        </label>
        <div className="tags">{c.personality.map((t) => <Tag key={t}>{t}</Tag>)}</div>
        <ArcLine stages={c.arc_stages} />
        {quote && <blockquote>「{quote.quote}」<cite>第{cnNum(quote.chapter)}回</cite></blockquote>}
        <footer>
          {edited && <span className="ld-keep">重新拆解时，这张卡会原样保留</span>}
          <span className="spacer" />
          {edited && <button className="btn text sm" onClick={() => { setSummary(c.summary); setEditing(false); }}>还原</button>}
          <button className="btn primary sm" onClick={() => setEditing((v) => !v)}>{editing ? "完成" : "改一笔"}</button>
        </footer>
      </div>
      <div className="ld-card-hint">{editing ? "随便改几个字，看看会发生什么" : "这是一张真的人物卡——点「改一笔」"}</div>
    </div>
  );
}

function ArcLine({ stages }: { stages: { chapter: number; title: string; state: string }[] }): ReactNode {
  if (!stages.length) return null;
  const total = demo.chapters.length;
  return (
    <div className="ld-arc">
      <div className="ld-arc-track">
        {stages.map((s, i) => (
          <span key={s.chapter} className={i % 2 ? "down" : ""} style={{ left: `${((s.chapter - 0.5) / total) * 100}%` }} title={s.state}>
            <i /><b>{s.title}</b><small>第{cnNum(s.chapter)}回</small>
          </span>
        ))}
      </div>
    </div>
  );
}
