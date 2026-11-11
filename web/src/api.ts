// 与 server/schemas.py 一一对应。改字段时两边一起改。

export interface Evidence { chapter: number; quote: string }
interface CardBase { id: string; origin: "ai" | "user"; user_edited: boolean; evidence: Evidence[] }

export type Role = "protagonist" | "antagonist" | "major" | "supporting" | "minor";
export interface ArcStage { chapter: number; title: string; state: string }
export interface Character extends CardBase {
  kind: "character"; name: string; aliases: string[]; role: Role; identity: string; summary: string;
  personality: string[]; motivation: string; conflict: string; appearance: string; background: string;
  abilities: string[]; faction: string; arc: string; arc_stages: ArcStage[]; chapters: number[];
  importance: number;
}
export type RelationCategory =
  | "family" | "romance" | "friend" | "ally" | "mentor" | "servant" | "rival" | "enemy" | "other";
export interface Relationship extends CardBase {
  kind: "relationship"; source: string; target: string; category: RelationCategory; label: string;
  description: string; strength: number; changes: { chapter: number; note: string }[];
}
export interface Plotline extends CardBase {
  kind: "plotline"; title: string; type: "main" | "sub" | "hidden"; summary: string; question: string;
  status: "open" | "ongoing" | "resolved"; characters: string[];
}
export type Beat = "setup" | "inciting" | "development" | "turn" | "climax" | "resolution";
export interface StoryEvent extends CardBase {
  kind: "event"; chapter: number; title: string; summary: string; beat: Beat; weight: number;
  plotlines: string[]; characters: string[];
}
export interface ForeshadowPoint { chapter: number; detail: string }
export interface Foreshadowing extends CardBase {
  kind: "foreshadowing"; title: string; description: string; plant: ForeshadowPoint;
  payoffs: ForeshadowPoint[]; status: "open" | "partial" | "resolved"; characters: string[];
}
export interface Setting extends CardBase {
  kind: "setting"; name: string; category: "location" | "faction" | "item" | "rule" | "concept";
  description: string; chapters: number[];
}
export type Card = Character | Relationship | Plotline | StoryEvent | Foreshadowing | Setting;
export type CardKind = Card["kind"];

export interface Act { title: string; start: number; end: number; summary: string }
export interface Overview {
  logline: string; synopsis: string; genres: string[]; themes: string[]; style: string; acts: Act[];
}
export interface ChapterDigest {
  index: number; title: string; words: number; summary: string; tension: number; pov: string;
  characters: string[];
}
export interface Job {
  id: string; status: "queued" | "running" | "done" | "failed" | "cancelled"; stage: string;
  done: number; total: number; message: string; error: string; prompt_tokens: number;
  completion_tokens: number; provider: string; model: string;
}
export interface Book {
  id: string; title: string; author: string; source_kind: "reference" | "own";
  status: "draft" | "queued" | "analyzing" | "ready" | "failed"; word_count: number;
  chapter_count: number; character_count: number; logline: string; is_demo: boolean;
  created_at: string; updated_at: string; job: Job | null;
  warnings?: string[] | null;
}
export interface Board {
  book: Book; overview: Overview; chapters: ChapterDigest[]; characters: Character[];
  relationships: Relationship[]; plotlines: Plotline[]; events: StoryEvent[];
  foreshadowings: Foreshadowing[]; settings: Setting[];
}
export interface BoardExport { format: "xumai-board"; version: 1; exported_at: string; board: Board }
export interface ChapterText { index: number; title: string; content: string; words: number }
export interface ChapterPatch { title: string }
// offset 按 Unicode 字符计数；含 emoji 时请勿直接使用 JS 字符串的 length。
export interface ChapterSplit { offset: number; title?: string | null }
export interface RuntimeInfo { provider: string; model: string; ready: boolean; auth_mode: "local" | "accounts" }
export interface User { id: string; email: string; created_at: string }
export interface AuthCredentials { email: string; password: string }
// 约 0.7 token/汉字的粗估，不含重试和输出 token，非实际账单。
export interface AnalysisEstimate {
  chapters: number; chars: number; calls: number; prompt_tokens_estimate: number;
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, init);
  } catch {
    throw new ApiError(0, "连不上服务，请确认后端已启动。");
  }
  if (response.status === 204) return undefined as T;
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = body?.detail;
    throw new ApiError(response.status, typeof detail === "string" ? detail : "请求没有成功，请稍后再试。");
  }
  return body as T;
}

const json = (method: string, data: unknown): RequestInit => ({
  method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
});

export const api = {
  me: () => request<User>("/auth/me"),
  register: (data: AuthCredentials) => request<User>("/auth/register", json("POST", data)),
  login: (data: AuthCredentials) => request<User>("/auth/login", json("POST", data)),
  logout: () => request<void>("/auth/logout", { method: "POST" }),
  runtime: () => request<RuntimeInfo>("/runtime"),
  books: () => request<Book[]>("/books"),
  book: (id: string) => request<Book>(`/books/${id}`),
  importBook: (form: FormData) => request<Book>("/books", { method: "POST", body: form }),
  importBoard: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<Book>("/books/import-board", { method: "POST", body: form });
  },
  exportUrl: (id: string, format: "md" | "json" = "md") => `/api/books/${encodeURIComponent(id)}/export?format=${format}`,
  patchBook: (id: string, patch: Partial<Pick<Book, "title" | "author" | "source_kind">> & { overview?: Overview }) =>
    request<Book>(`/books/${id}`, json("PATCH", patch)),
  deleteBook: (id: string) => request<void>(`/books/${id}`, { method: "DELETE" }),
  analyze: (id: string, fresh = false) =>
    request<Job>(`/books/${id}/analyze?fresh=${fresh}`, { method: "POST" }),
  cancel: (id: string) => request<Book>(`/books/${id}/cancel`, { method: "POST" }),
  board: (id: string) => request<Board>(`/books/${id}/board`),
  estimate: (id: string) => request<AnalysisEstimate>(`/books/${id}/estimate`),
  chapter: (id: string, index: number) => request<ChapterText>(`/books/${id}/chapters/${index}`),
  patchChapter: (id: string, index: number, patch: ChapterPatch) =>
    request<Book>(`/books/${id}/chapters/${index}`, json("PATCH", patch)),
  mergeChapter: (id: string, index: number) =>
    request<Book>(`/books/${id}/chapters/${index}/merge`, { method: "POST" }),
  splitChapter: (id: string, index: number, split: ChapterSplit) =>
    request<Book>(`/books/${id}/chapters/${index}/split`, json("POST", split)),
  deleteChapter: (id: string, index: number) =>
    request<Book>(`/books/${id}/chapters/${index}`, { method: "DELETE" }),
  createCard: (id: string, card: Partial<Card> & { kind: CardKind }) =>
    request<Card>(`/books/${id}/cards`, json("POST", card)),
  patchCard: (id: string, cardId: string, patch: Record<string, unknown>) =>
    request<Card>(`/books/${id}/cards/${cardId}`, json("PATCH", patch)),
  deleteCard: (id: string, cardId: string) =>
    request<void>(`/books/${id}/cards/${cardId}`, { method: "DELETE" }),
};
