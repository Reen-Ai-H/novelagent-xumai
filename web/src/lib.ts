import type { Beat, Board, CardKind, Character, RelationCategory, Role } from "./api";

// 剧情线与人物共用的一组矿物色：黛蓝、朱砂、松绿、赭黄、藕紫、石青、胭脂、苍灰。
export const PALETTE = ["#2B4C7E", "#C8452F", "#3F7D6B", "#B8862B", "#7A5C8E", "#2F7F95", "#A8456B", "#6B7280"];

export function hash(text: string): number {
  let h = 0;
  for (let i = 0; i < text.length; i++) h = (h * 31 + text.charCodeAt(i)) >>> 0;
  return h;
}

export const colorOf = (key: string) => PALETTE[hash(key) % PALETTE.length];
// 朱砂留给主角，其余人物从剩下的颜色里取，避免「满纸皆红」。
const CAST_COLORS = PALETTE.filter((c) => c !== "#C8452F");
export const charColor = (name: string, role?: Role) =>
  role === "protagonist" ? "var(--accent)" : CAST_COLORS[hash(name) % CAST_COLORS.length];

export const ROLE_LABEL: Record<Role, string> = {
  protagonist: "主角", antagonist: "对立者", major: "重要人物", supporting: "配角", minor: "次要",
};
export const ROLE_ORDER: Role[] = ["protagonist", "antagonist", "major", "supporting", "minor"];

export const RELATION_LABEL: Record<RelationCategory, string> = {
  family: "亲属", romance: "情感", friend: "朋友", ally: "同盟", mentor: "师承",
  servant: "主仆", rival: "较量", enemy: "敌对", other: "其他",
};
export const RELATION_COLOR: Record<RelationCategory, string> = {
  family: "#8C7B5A", romance: "#C8452F", friend: "#3F7D6B", ally: "#2F7F95", mentor: "#7A5C8E",
  servant: "#9A9488", rival: "#B8862B", enemy: "#1C1B19", other: "#9A9488",
};

export const BEAT_LABEL: Record<Beat, string> = {
  setup: "铺垫", inciting: "起因", development: "发展", turn: "转折", climax: "高潮", resolution: "收束",
};
export const PLOT_TYPE = { main: "主线", sub: "支线", hidden: "暗线" } as const;
export const PLOT_STATUS = { open: "悬而未决", ongoing: "推进中", resolved: "已收束" } as const;
export const FORE_STATUS = { open: "未回收", partial: "部分回收", resolved: "已回收" } as const;
export const SETTING_LABEL = {
  location: "地点", faction: "势力", item: "物件", rule: "规则", concept: "概念",
} as const;
export const KIND_LABEL: Record<CardKind, string> = {
  character: "人物", relationship: "关系", plotline: "剧情线", event: "事件",
  foreshadowing: "伏笔", setting: "设定",
};

export function formatWords(n: number): string {
  if (n >= 10000) return `${(n / 10000).toFixed(n >= 100000 ? 0 : 1)} 万字`;
  return `${n.toLocaleString()} 字`;
}

export function timeAgo(iso: string): string {
  const diff = (Date.now() - new Date(iso).getTime()) / 1000;
  if (!isFinite(diff)) return "";
  if (diff < 60) return "刚刚";
  if (diff < 3600) return `${Math.floor(diff / 60)} 分钟前`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} 小时前`;
  if (diff < 86400 * 30) return `${Math.floor(diff / 86400)} 天前`;
  return new Date(iso).toLocaleDateString("zh-CN");
}

/** 人物按重要度排序，并附带 id → 人物 的索引，供各视图把 id 翻译回名字。 */
export function indexBoard(board: Board) {
  const cast = [...board.characters].sort((a, b) => b.importance - a.importance);
  const byId = new Map<string, Character>(cast.map((c) => [c.id, c]));
  const lineColor = new Map(board.plotlines.map((p, i) => [p.id, PALETTE[i % PALETTE.length]]));
  // 每人一个不重复的印文：优先取名字的末字，撞字时依次往前换（宝玉→玉，黛玉→黛）。
  const glyph = new Map<string, string>();
  const used = new Set<string>();
  for (const c of cast) {
    const chars = [...c.name].reverse();
    const pick = chars.find((ch) => !used.has(ch)) ?? chars[0] ?? "？";
    used.add(pick);
    glyph.set(c.name, pick);
  }
  return { cast, byId, lineColor, glyph, name: (id: string) => byId.get(id)?.name ?? "（已删除）" };
}
export type BoardIndex = ReturnType<typeof indexBoard>;

/** 印章上的那个字：两字以上取名（末字），单字取本身。 */
export const sealChar = (name: string) => name[name.length - 1] ?? "？";
