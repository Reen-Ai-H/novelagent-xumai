import { useMemo, useState } from "react";
import { api, type Card, type CardKind, type Character } from "../api";
import {
  BEAT_LABEL, FORE_STATUS, KIND_LABEL, PLOT_STATUS, PLOT_TYPE, RELATION_LABEL, ROLE_LABEL, SETTING_LABEL,
} from "../lib";
import { Ch, Drawer, Seal, Tag, toast, useBoard } from "../ui";

/**
 * 六种卡片共用一个编辑抽屉，每种卡片只需要在 FIELDS 里声明字段。
 * 新增字段：改 server/schemas.py → web/src/api.ts → 这里加一行。
 */
type Option = [value: string, label: string];
type Field =
  | { key: string; label: string; type: "text" | "area" | "tags" | "number" | "chapter" | "chapters"; hint?: string; min?: number; max?: number }
  | { key: string; label: string; type: "select"; options: Option[] }
  | { key: string; label: string; type: "character" | "characters" | "plotlines" }
  | { key: string; label: string; type: "rows"; cols: { key: string; label: string; type?: "chapter" }[] };

const opts = (map: Record<string, string>): Option[] => Object.entries(map) as Option[];

const FIELDS: Record<CardKind, Field[]> = {
  character: [
    { key: "name", label: "姓名", type: "text" },
    { key: "aliases", label: "别称", type: "tags", hint: "用逗号或回车分隔" },
    { key: "role", label: "定位", type: "select", options: opts(ROLE_LABEL) },
    { key: "importance", label: "重要度", type: "number", min: 0, max: 100 },
    { key: "identity", label: "身份", type: "text" },
    { key: "faction", label: "所属", type: "text" },
    { key: "summary", label: "一句话印象", type: "area" },
    { key: "personality", label: "性格", type: "tags" },
    { key: "motivation", label: "想要什么", type: "area" },
    { key: "conflict", label: "内在矛盾", type: "area" },
    { key: "appearance", label: "外貌", type: "area" },
    { key: "background", label: "出身与经历", type: "area" },
    { key: "abilities", label: "能力", type: "tags" },
    { key: "arc", label: "人物弧光", type: "area" },
    { key: "arc_stages", label: "转变节点", type: "rows", cols: [{ key: "chapter", label: "章", type: "chapter" }, { key: "title", label: "节点" }, { key: "state", label: "状态" }] },
    { key: "chapters", label: "出场章节", type: "chapters" },
  ],
  relationship: [
    { key: "source", label: "人物 A", type: "character" },
    { key: "target", label: "人物 B", type: "character" },
    { key: "category", label: "类型", type: "select", options: opts(RELATION_LABEL) },
    { key: "label", label: "称谓", type: "text", hint: "如：师徒、表兄妹、死敌" },
    { key: "strength", label: "紧密程度", type: "number", min: 1, max: 5 },
    { key: "description", label: "关系实质", type: "area" },
    { key: "changes", label: "关系变化", type: "rows", cols: [{ key: "chapter", label: "章", type: "chapter" }, { key: "note", label: "发生了什么" }] },
  ],
  plotline: [
    { key: "title", label: "名称", type: "text" },
    { key: "type", label: "类型", type: "select", options: opts(PLOT_TYPE) },
    { key: "status", label: "状态", type: "select", options: opts(PLOT_STATUS) },
    { key: "summary", label: "来龙去脉", type: "area" },
    { key: "question", label: "核心悬念", type: "area" },
    { key: "characters", label: "相关人物", type: "characters" },
  ],
  event: [
    { key: "title", label: "事件", type: "text" },
    { key: "chapter", label: "所在章节", type: "chapter" },
    { key: "beat", label: "节拍", type: "select", options: opts(BEAT_LABEL) },
    { key: "weight", label: "分量", type: "number", min: 1, max: 5 },
    { key: "summary", label: "经过", type: "area" },
    { key: "plotlines", label: "所属剧情线", type: "plotlines" },
    { key: "characters", label: "参与人物", type: "characters" },
  ],
  foreshadowing: [
    { key: "title", label: "名称", type: "text" },
    { key: "status", label: "状态", type: "select", options: opts(FORE_STATUS) },
    { key: "description", label: "指向什么", type: "area" },
    { key: "plant.chapter", label: "埋下于", type: "chapter" },
    { key: "plant.detail", label: "埋下时的细节", type: "area" },
    { key: "payoffs", label: "回收", type: "rows", cols: [{ key: "chapter", label: "章", type: "chapter" }, { key: "detail", label: "如何回应" }] },
    { key: "characters", label: "相关人物", type: "characters" },
  ],
  setting: [
    { key: "name", label: "名称", type: "text" },
    { key: "category", label: "类别", type: "select", options: opts(SETTING_LABEL) },
    { key: "description", label: "说明", type: "area" },
    { key: "chapters", label: "出现章节", type: "chapters" },
  ],
};

const BLANK: Record<CardKind, Record<string, unknown>> = {
  character: { name: "", aliases: [], role: "supporting", importance: 50, personality: [], abilities: [], arc_stages: [], chapters: [] },
  relationship: { source: "", target: "", category: "other", label: "", strength: 3, changes: [] },
  plotline: { title: "", type: "sub", status: "ongoing", characters: [] },
  event: { title: "", chapter: 1, beat: "development", weight: 3, plotlines: [], characters: [] },
  foreshadowing: { title: "", status: "open", plant: { chapter: 1, detail: "" }, payoffs: [], characters: [] },
  setting: { name: "", category: "concept", chapters: [] },
};

const get = (obj: Record<string, unknown>, path: string): unknown =>
  path.split(".").reduce<unknown>((o, k) => (o as Record<string, unknown> | undefined)?.[k], obj);
function set(obj: Record<string, unknown>, path: string, value: unknown): Record<string, unknown> {
  const [head, ...rest] = path.split(".");
  if (!rest.length) return { ...obj, [head]: value };
  return { ...obj, [head]: set((obj[head] as Record<string, unknown>) ?? {}, rest.join("."), value) };
}
const parseList = (text: string) => text.split(/[,，、\n]/).map((s) => s.trim()).filter(Boolean);
const parseChapters = (text: string) =>
  [...new Set(parseList(text.replace(/\s+/g, ",")).flatMap((part) => {
    const [a, b] = part.split(/[-–~]/).map(Number);
    if (!a) return [];
    return b && b >= a ? Array.from({ length: b - a + 1 }, (_, i) => a + i) : [a];
  }))].sort((x, y) => x - y);

export type DrawerTarget = { mode: "edit"; card: Card } | { mode: "new"; kind: CardKind; preset?: Record<string, unknown> };

export function CardDrawer({ target, onClose }: { target: DrawerTarget; onClose: () => void }) {
  const { board, reload } = useBoard();
  const kind = target.mode === "edit" ? target.card.kind : target.kind;
  const isChar = target.mode === "edit" && target.card.kind === "character";
  const [editing, setEditing] = useState(!isChar);
  const [draft, setDraft] = useState<Record<string, unknown>>(() =>
    target.mode === "edit" ? (target.card as unknown as Record<string, unknown>) : { ...BLANK[kind], ...target.preset });
  const [busy, setBusy] = useState(false);
  const update = (key: string, value: unknown) => setDraft((d) => set(d, key, value));

  const title = (draft.name ?? draft.title ?? "") as string;
  const valid = kind === "relationship"
    ? Boolean(draft.source && draft.target && draft.source !== draft.target)
    : title.trim().length > 0;

  async function save() {
    setBusy(true);
    try {
      const body = Object.fromEntries(FIELDS[kind].map((f) => f.key.split(".")[0]).map((k) => [k, draft[k]]));
      if (target.mode === "edit") await api.patchCard(board.book.id, target.card.id, body);
      else await api.createCard(board.book.id, { ...body, kind } as never);
      await reload();
      toast("已保存");
      onClose();
    } catch (e) {
      toast((e as Error).message, "error");
    } finally {
      setBusy(false);
    }
  }
  async function remove() {
    if (target.mode !== "edit" || !confirm(`删除这张${KIND_LABEL[kind]}卡？此操作不可撤销。`)) return;
    setBusy(true);
    try {
      await api.deleteCard(board.book.id, target.card.id);
      await reload();
      toast("已删除");
      onClose();
    } catch (e) {
      toast((e as Error).message, "error");
      setBusy(false);
    }
  }

  const head = (
    <>
      <span className="drawer-kind">{KIND_LABEL[kind]}</span>
      {target.mode === "new" ? `新建${KIND_LABEL[kind]}` : title || KIND_LABEL[kind]}
      {target.mode === "edit" && target.card.user_edited && <Tag tone="accent">已手动修改</Tag>}
    </>
  );

  if (!editing && isChar) {
    return (
      <Drawer wide title={head} onClose={onClose} footer={<button className="btn primary" onClick={() => setEditing(true)}>编辑人物卡</button>}>
        <CharacterProfile c={target.card as Character} />
      </Drawer>
    );
  }
  return (
    <Drawer
      wide={kind === "character"} title={head} onClose={onClose}
      footer={
        <>
          {target.mode === "edit" && <button className="btn danger" disabled={busy} onClick={remove}>删除</button>}
          <span className="spacer" />
          <button className="btn ghost" onClick={isChar ? () => setEditing(false) : onClose}>取消</button>
          <button className="btn primary" disabled={busy || !valid} onClick={save}>{busy ? "保存中…" : "保存"}</button>
        </>
      }
    >
      <div className="form">
        {FIELDS[kind].map((f) => <FieldRow key={f.key} field={f} value={get(draft, f.key)} onChange={(v) => update(f.key, v)} />)}
      </div>
    </Drawer>
  );
}

function FieldRow({ field, value, onChange }: { field: Field; value: unknown; onChange: (v: unknown) => void }) {
  const { board, idx } = useBoard();
  const total = board.chapters.length || 1;
  const short = field.type === "select" || field.type === "number" || field.type === "chapter" || field.type === "character";
  let control: JSX.Element;
  switch (field.type) {
    case "text":
      control = <input value={(value as string) ?? ""} placeholder={field.hint} onChange={(e) => onChange(e.target.value)} />;
      break;
    case "area":
      control = <AutoArea value={(value as string) ?? ""} onChange={onChange} />;
      break;
    case "tags":
      control = <ListInput value={(value as string[]) ?? []} parse={parseList} show={(v) => v.join("，")} onChange={onChange} placeholder={field.hint ?? "用逗号分隔"} />;
      break;
    case "chapters":
      control = <ListInput value={(value as number[]) ?? []} parse={parseChapters} show={compressChapters} onChange={onChange} placeholder="如 1-3, 7, 12" />;
      break;
    case "number":
    case "chapter": {
      const min = field.type === "chapter" ? 1 : field.min ?? 0;
      const max = field.type === "chapter" ? total : field.max ?? 100;
      control = <input type="number" min={min} max={max} value={(value as number) ?? min}
        onChange={(e) => onChange(Math.max(min, Math.min(max, Number(e.target.value) || min)))} />;
      break;
    }
    case "select":
      control = <select value={(value as string) ?? ""} onChange={(e) => onChange(e.target.value)}>
        {field.options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
      </select>;
      break;
    case "character":
      control = <select value={(value as string) ?? ""} onChange={(e) => onChange(e.target.value)}>
        <option value="">请选择</option>
        {idx.cast.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
      </select>;
      break;
    case "characters":
    case "plotlines": {
      const all = field.type === "characters" ? idx.cast.map((c) => [c.id, c.name]) : board.plotlines.map((p) => [p.id, p.title]);
      const picked = new Set((value as string[]) ?? []);
      control = <div className="chips">
        {all.map(([id, label]) => (
          <button key={id} type="button" className={`chip ${picked.has(id) ? "on" : ""}`}
            onClick={() => { const next = new Set(picked); next.has(id) ? next.delete(id) : next.add(id); onChange([...next]); }}>
            {label}
          </button>
        ))}
        {!all.length && <span className="muted">还没有可选项</span>}
      </div>;
      break;
    }
    case "rows": {
      const rows = ((value as Record<string, unknown>[]) ?? []);
      control = <div className="rows">
        {rows.map((row, i) => (
          <div className="row" key={i}>
            {field.cols.map((col) => col.type === "chapter"
              ? <input key={col.key} className="row-ch" type="number" min={1} max={total} value={(row[col.key] as number) ?? 1} aria-label={col.label}
                  onChange={(e) => onChange(rows.map((r, k) => k === i ? { ...r, [col.key]: Math.max(1, Number(e.target.value) || 1) } : r))} />
              : <input key={col.key} placeholder={col.label} value={(row[col.key] as string) ?? ""}
                  onChange={(e) => onChange(rows.map((r, k) => k === i ? { ...r, [col.key]: e.target.value } : r))} />)}
            <button type="button" className="icon-btn" aria-label="移除" onClick={() => onChange(rows.filter((_, k) => k !== i))}>✕</button>
          </div>
        ))}
        <button type="button" className="btn ghost sm" onClick={() => onChange([...rows, Object.fromEntries(field.cols.map((c) => [c.key, c.type === "chapter" ? 1 : ""]))])}>＋ 添加一条</button>
      </div>;
    }
  }
  return <label className={`field ${short ? "short" : ""}`}><span>{field.label}</span>{control}</label>;
}

function AutoArea({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return <textarea value={value} rows={Math.min(8, Math.max(2, Math.ceil(value.length / 34)))} onChange={(e) => onChange(e.target.value)} />;
}

/** 文本框里自由输入，失焦时再解析成数组，避免打字过程中被格式化打断。 */
function ListInput<T>({ value, parse, show, onChange, placeholder }: {
  value: T[]; parse: (text: string) => T[]; show: (v: T[]) => string; onChange: (v: T[]) => void; placeholder?: string;
}) {
  const [text, setText] = useState(() => show(value));
  return <input value={text} placeholder={placeholder} onChange={(e) => { setText(e.target.value); onChange(parse(e.target.value)); }} onBlur={() => setText(show(parse(text)))} />;
}

export function compressChapters(list: number[]): string {
  const out: string[] = [];
  const sorted = [...list].sort((a, b) => a - b);
  for (let i = 0; i < sorted.length; i++) {
    let j = i;
    while (sorted[j + 1] === sorted[j] + 1) j++;
    out.push(j > i + 1 ? `${sorted[i]}-${sorted[j]}` : j > i ? `${sorted[i]}, ${sorted[j]}` : `${sorted[i]}`);
    i = j;
  }
  return out.join(", ");
}

function CharacterProfile({ c }: { c: Character }) {
  const { board, idx, open, read } = useBoard();
  const relations = useMemo(() => board.relationships.filter((r) => r.source === c.id || r.target === c.id), [board, c.id]);
  const events = useMemo(() => board.events.filter((e) => e.characters.includes(c.id)).sort((a, b) => a.chapter - b.chapter), [board, c.id]);
  const total = board.chapters.length;
  const Block = ({ label, text }: { label: string; text: string }) => text ? <div className="pf-block"><h4>{label}</h4><p>{text}</p></div> : null;
  return (
    <div className="profile">
      <div className="pf-head">
        <Seal name={c.name} role={c.role} size={72} />
        <div>
          <h2>{c.name}</h2>
          <div className="pf-meta">{ROLE_LABEL[c.role]}{c.identity && ` · ${c.identity}`}{c.faction && ` · ${c.faction}`}</div>
          {c.aliases.length > 0 && <div className="pf-alias">又称 {c.aliases.join("、")}</div>}
        </div>
      </div>
      {c.summary && <p className="pf-summary">{c.summary}</p>}
      {c.personality.length > 0 && <div className="tags">{c.personality.map((t) => <Tag key={t}>{t}</Tag>)}</div>}

      <div className="pf-presence" title="出场章节">
        {Array.from({ length: total }, (_, i) => <i key={i} className={c.chapters.includes(i + 1) ? "on" : ""} />)}
      </div>
      <div className="pf-presence-note">出场 {c.chapters.length} / {total} 章</div>

      <div className="pf-grid">
        <Block label="想要什么" text={c.motivation} />
        <Block label="内在矛盾" text={c.conflict} />
        <Block label="外貌" text={c.appearance} />
        <Block label="出身与经历" text={c.background} />
      </div>
      {c.abilities.length > 0 && <div className="pf-block"><h4>能力</h4><div className="tags">{c.abilities.map((t) => <Tag key={t} tone="muted">{t}</Tag>)}</div></div>}

      {(c.arc || c.arc_stages.length > 0) && (
        <div className="pf-block">
          <h4>人物弧光</h4>
          {c.arc && <p>{c.arc}</p>}
          <ol className="arc">
            {c.arc_stages.map((s, i) => <li key={i}><Ch n={s.chapter} onClick={() => read(s.chapter)} /><b>{s.title}</b><span>{s.state}</span></li>)}
          </ol>
        </div>
      )}

      {relations.length > 0 && (
        <div className="pf-block">
          <h4>人物关系</h4>
          <div className="pf-rels">
            {relations.map((r) => {
              const other = idx.byId.get(r.source === c.id ? r.target : r.source);
              return (
                <button key={r.id} onClick={() => open(r)}>
                  {other && <Seal name={other.name} role={other.role} size={28} />}
                  <span><b>{other?.name ?? "（已删除）"}</b><small>{r.label || RELATION_LABEL[r.category]}</small></span>
                </button>
              );
            })}
          </div>
        </div>
      )}

      {events.length > 0 && (
        <div className="pf-block">
          <h4>参与的事件</h4>
          <ul className="pf-events">
            {events.map((e) => <li key={e.id}><Ch n={e.chapter} /><button className="link" onClick={() => open(e)}>{e.title}</button></li>)}
          </ul>
        </div>
      )}

      {c.evidence.length > 0 && (
        <div className="pf-block">
          <h4>原文印证</h4>
          {c.evidence.map((ev, i) => <blockquote key={i}>{ev.quote}<cite><Ch n={ev.chapter} onClick={() => read(ev.chapter)} /></cite></blockquote>)}
        </div>
      )}
    </div>
  );
}
