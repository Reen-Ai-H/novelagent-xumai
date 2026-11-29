/**
 * 静态演示站的「后端」：没有服务器时，接口由这份浏览器内的示例数据代答。
 * 数据来自 server/demo/hongloumeng.json，返回形状与真实后端（server/store.py 的 board / _book）一致。
 * 只支持浏览和编辑示例；编辑结果存在本机 localStorage，导入、拆解等需要模型的操作一律拒绝。
 */
import seedText from "../../../server/demo/hongloumeng.json?raw";
import {
  ApiError, type Book, type Board, type Card, type CardKind, type ChapterDigest, type ChapterText,
  type Overview, type RuntimeInfo,
} from "../api";

const STORAGE_KEY = "xumai-demo-v1";
const DELAY_MS = 120;
const READ_ONLY = "在线演示版只能浏览和编辑示例。导入自己的小说请在本地运行叙脉。";
const NOT_FOUND = "没有找到这部作品或这张卡片。";

interface BookState {
  id: string; title: string; author: string; source_kind: Book["source_kind"]; is_demo: boolean;
  created_at: string; updated_at: string; overview: Overview; chapters: ChapterDigest[]; cards: Card[];
}
interface State { version: 1; books: BookState[] }

interface Seed {
  book: { id: string; title: string; author: string; source_kind: Book["source_kind"] };
  overview: Partial<Overview>;
  chapters: Partial<Omit<ChapterDigest, "index">>[];
  cards: Record<string, unknown>[];
}

// 与 server/schemas.py 中各卡片的默认值一致；示例 JSON 或新建表单缺字段时用它补齐。
const BASE = { id: "", origin: "ai", user_edited: false, evidence: [] };
const DEFAULTS: Record<CardKind, Record<string, unknown>> = {
  character: {
    aliases: [], role: "supporting", identity: "", summary: "", personality: [], motivation: "", conflict: "",
    appearance: "", background: "", abilities: [], faction: "", arc: "", arc_stages: [], chapters: [], importance: 50,
  },
  relationship: { category: "other", label: "", description: "", strength: 3, changes: [] },
  plotline: { type: "sub", summary: "", question: "", status: "ongoing", characters: [] },
  event: { summary: "", beat: "development", weight: 3, plotlines: [], characters: [] },
  foreshadowing: { description: "", payoffs: [], status: "open", characters: [] },
  setting: { category: "concept", description: "", chapters: [] },
};
const CHAPTER_DEFAULTS: Omit<ChapterDigest, "index"> = { title: "", words: 0, summary: "", tension: 0, pov: "", characters: [] };
const KINDS = Object.keys(DEFAULTS) as CardKind[];

const now = () => new Date().toISOString().replace(/\.\d{3}Z$/, "+00:00");
const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value)) as T;
const newId = (prefix: string) => `${prefix}_${Math.random().toString(16).slice(2, 14).padEnd(12, "0")}`;

function normalizeCard(raw: Record<string, unknown>, kind: CardKind): Card {
  return { ...BASE, ...DEFAULTS[kind], ...raw, kind } as unknown as Card;
}

function seedState(): State {
  const seed = JSON.parse(seedText) as Seed;
  const ts = now();
  return {
    version: 1,
    books: [{
      ...seed.book,
      is_demo: true,
      created_at: ts,
      updated_at: ts,
      overview: { logline: "", synopsis: "", genres: [], themes: [], style: "", acts: [], ...seed.overview },
      chapters: seed.chapters.map((c, i) => ({ ...CHAPTER_DEFAULTS, ...c, index: i + 1 })),
      cards: seed.cards.map((c) => normalizeCard(c, c.kind as CardKind)),
    }],
  };
}

function load(): State {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw) as State;
      if (parsed?.version === 1 && Array.isArray(parsed.books)) return parsed;
    }
  } catch { /* 隐私模式或存储被禁用时退回内存 */ }
  return seedState();
}

let state: State | null = null;
const current = () => (state ??= load());

function save() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(current()));
  } catch { /* 存不下就只留在内存里 */ }
}

/** 清空本机保存的演示改动，恢复到初始示例。 */
export function resetDemo(): void {
  try {
    localStorage.removeItem(STORAGE_KEY);
  } catch { /* ignore */ }
  state = seedState();
}

function toBook(b: BookState): Book {
  return {
    id: b.id, title: b.title, author: b.author, source_kind: b.source_kind, status: "ready",
    word_count: b.chapters.reduce((s, c) => s + c.words, 0), chapter_count: b.chapters.length,
    character_count: b.cards.filter((c) => c.kind === "character").length, logline: b.overview.logline ?? "",
    is_demo: b.is_demo, created_at: b.created_at, updated_at: b.updated_at, job: null, warnings: null,
  };
}

function toBoard(b: BookState): Board {
  const of = <K extends CardKind>(kind: K) => clone(b.cards.filter((c) => c.kind === kind)) as Extract<Card, { kind: K }>[];
  return {
    book: toBook(b), overview: clone(b.overview), chapters: clone(b.chapters),
    characters: of("character"), relationships: of("relationship"), plotlines: of("plotline"),
    events: of("event"), foreshadowings: of("foreshadowing"), settings: of("setting"),
  };
}

function findBook(id: string): BookState {
  const book = current().books.find((b) => b.id === id);
  if (!book) throw new ApiError(404, NOT_FOUND);
  return book;
}

function body(init?: RequestInit): Record<string, unknown> {
  if (typeof init?.body !== "string") return {};
  try {
    return JSON.parse(init.body) as Record<string, unknown>;
  } catch {
    throw new ApiError(422, "请求内容格式不正确。");
  }
}

function route(method: string, path: string, init?: RequestInit): unknown {
  const parts = path.split("?")[0].split("/").filter(Boolean).map(decodeURIComponent);
  const [head, bookId, sub, subId, extra] = parts;

  if (method === "GET" && head === "runtime" && parts.length === 1) {
    return { provider: "demo", model: "在线演示", ready: false } satisfies RuntimeInfo;
  }
  if (head !== "books") throw new ApiError(404, "这个接口不存在。");

  if (parts.length === 1) {
    if (method === "GET") {
      return [...current().books].sort((a, b) => b.updated_at.localeCompare(a.updated_at)).map(toBook);
    }
    throw new ApiError(403, READ_ONLY); // 导入
  }

  const book = findBook(bookId);
  if (parts.length === 2) {
    if (method === "GET") return toBook(book);
    if (method === "PATCH") {
      const patch = body(init);
      if (typeof patch.title === "string") book.title = patch.title;
      if (typeof patch.author === "string") book.author = patch.author;
      if (patch.source_kind === "reference" || patch.source_kind === "own") book.source_kind = patch.source_kind;
      if (patch.overview && typeof patch.overview === "object") book.overview = { ...book.overview, ...(patch.overview as Overview) };
      book.updated_at = now();
      save();
      return toBook(book);
    }
    if (method === "DELETE") {
      const s = current();
      s.books = s.books.filter((b) => b.id !== book.id);
      save();
      return undefined;
    }
  }

  if (method === "GET" && sub === "board" && parts.length === 3) return toBoard(book);

  if (method === "GET" && sub === "chapters" && parts.length === 4) {
    const chapter = book.chapters.find((c) => c.index === Number(subId));
    if (!chapter) throw new ApiError(404, NOT_FOUND);
    return { index: chapter.index, title: chapter.title, content: "", words: chapter.words } satisfies ChapterText;
  }

  if (sub === "cards") {
    if (method === "POST" && parts.length === 3) {
      const raw = body(init);
      const kind = raw.kind as CardKind;
      if (!KINDS.includes(kind)) throw new ApiError(422, "卡片内容不符合格式要求。");
      const card = normalizeCard({ ...raw, id: newId("c"), origin: "user", user_edited: true }, kind);
      book.cards.push(card);
      book.updated_at = now();
      save();
      return clone(card);
    }
    if (parts.length === 4 && !extra) {
      const at = book.cards.findIndex((c) => c.id === subId);
      if (at < 0) throw new ApiError(404, NOT_FOUND);
      if (method === "PATCH") {
        const patch = Object.fromEntries(
          Object.entries(body(init)).filter(([k]) => !["id", "kind", "origin", "user_edited"].includes(k)),
        );
        const old = book.cards[at];
        const card = { ...old, ...patch, id: old.id, kind: old.kind, origin: old.origin, user_edited: true } as Card;
        book.cards[at] = card;
        book.updated_at = now();
        save();
        return clone(card);
      }
      if (method === "DELETE") {
        book.cards.splice(at, 1);
        save();
        return undefined;
      }
    }
  }

  // 拆解、取消、估算、分章修改等都需要正文或模型，演示版不提供。
  throw new ApiError(403, READ_ONLY);
}

export async function mockRequest<T>(path: string, init?: RequestInit): Promise<T> {
  await new Promise((resolve) => setTimeout(resolve, DELAY_MS));
  return route((init?.method ?? "GET").toUpperCase(), path, init) as T;
}
