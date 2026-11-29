import { forceCollide, forceLink, forceManyBody, forceSimulation, forceX, forceY } from "d3-force";
import { RELATION_COLOR } from "../lib";
import { cnNum, demo, demoStats, hanzi } from "./data";
import { BLUE, CINNABAR, GOLD, GREEN, INK, VIOLET, type GlyphOf, type OverlayInfo, type Scene, type Target } from "./GlyphField";

/**
 * 首页的五幕，全部由《红楼梦》前十八回的真实拆解结果画出：
 * 0 字海（开场）→ 1 逐回读完 → 2 人物星图 → 3 张力成山 → 4 伏笔千里。
 */
const SERIF = `"Noto Serif SC", "Songti SC", "SimSun", serif`;
const SANS = `"HarmonyOS Sans SC", "PingFang SC", "Microsoft YaHei UI", sans-serif`;

function rng(seed: number) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const clamp = (v: number, a = 0, b = 1) => Math.min(Math.max(v, a), b);

/** 画面里留给图形的区域：宽屏在右侧，左侧让给文字；窄屏在上半部分。 */
export function stage(w: number, h: number) {
  const mobile = w < 820;
  return mobile
    ? { x0: 18, x1: w - 18, y0: h * 0.1, y1: h * 0.55, mobile }
    : { x0: w * 0.42, x1: w * 0.91, y0: h * 0.14, y1: h * 0.86, mobile };
}

/** 不需要的粒子：沉到画面底部，透明。 */
const parked = (w: number, h: number, r: () => number): Target => ({ x: r() * w, y: h + 30, s: 8, a: 0, c: INK });

const CAST_COLORS = [BLUE, GREEN, VIOLET, GOLD];
const castColor = (i: number, role: string) => (role === "protagonist" ? CINNABAR : CAST_COLORS[i % CAST_COLORS.length]);
const CSS_COLOR = ["#efe9dc", "#ecc98a", "#ee6247", "#86aeea", "#72c9a9", "#c7a0e3"];

function wrap(ctx: CanvasRenderingContext2D, text: string, max: number): string[] {
  const lines: string[] = [];
  let line = "";
  for (const ch of text) {
    if (ctx.measureText(line + ch).width > max && line) { lines.push(line); line = ch; } else line += ch;
  }
  if (line) lines.push(line);
  return lines;
}

function tooltip(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, title: string, sub: string, body: string, color: string) {
  const width = Math.min(280, w - 32);
  ctx.font = `13px ${SANS}`;
  const lines = wrap(ctx, body, width - 28).slice(0, 4);
  const height = 62 + lines.length * 20;
  const left = clamp(x - width / 2, 16, w - width - 16);
  const top = y - height - 24 < 70 ? y + 28 : y - height - 24;
  ctx.fillStyle = "rgba(20, 22, 30, 0.92)";
  ctx.strokeStyle = "rgba(255, 244, 222, 0.16)";
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.roundRect(left, top, width, height, 10);
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = color;
  ctx.fillRect(left, top + 14, 3, 20);
  ctx.textAlign = "left";
  ctx.fillStyle = "#f4efe3";
  ctx.font = `700 16px ${SERIF}`;
  ctx.fillText(title, left + 16, top + 30);
  const tw = ctx.measureText(title).width;
  ctx.font = `12px ${SANS}`;
  ctx.fillStyle = "rgba(239, 233, 220, 0.55)";
  ctx.fillText(sub, left + 24 + tw, top + 30);
  ctx.font = `13px ${SANS}`;
  ctx.fillStyle = "rgba(239, 233, 220, 0.82)";
  lines.forEach((l, i) => ctx.fillText(l, left + 16, top + 56 + i * 20));
}

// ---------- 0 · 字海 ----------
export const heroScene = (w: number, h: number, n: number): Scene => {
  const r = rng(7);
  const mobile = w < 820;
  return {
    drift: 16,
    lamp: true,
    targets: Array.from({ length: n }, () => {
      const big = r() ** 3;
      const x = r() * w, y = r() * h;
      // 文字所在的一侧压暗，字海往右上方聚，不和标题抢。
      const quiet = mobile ? (y > h * 0.4 ? 0.35 : 1) : Math.min(Math.max((x / w - 0.18) / 0.45, 0.22), 1);
      return { x, y, s: 9 + big * 17, a: (0.06 + r() * 0.26 + big * 0.12) * quiet, c: r() < 0.07 ? GOLD : INK };
    }),
  };
};

// ---------- 1 · 逐回读完：十八回排成十八列竖排书页，右起左行 ----------
export const readScene = (w: number, h: number, n: number, G: GlyphOf): Scene => {
  const { x0, x1, y0, y1, mobile } = stage(w, h);
  const r = rng(11);
  const cols = demo.chapters.length;
  const colW = (x1 - x0) / cols;
  const s = Math.min(colW * 0.66, 15);
  const top = y0 + 34;
  const rows = Math.max(Math.floor((y1 - top) / (s * 1.22)), 4);
  const per = Math.floor(n / cols);
  const colOf = new Int16Array(n).fill(-1);
  const targets: Target[] = [];
  for (let k = 0; k < n; k++) {
    const col = Math.floor(k / per), row = k % per;
    if (col >= cols || row >= rows) { targets.push(parked(w, h, r)); continue; }
    const text = hanzi(demo.chapters[col].title + demo.chapters[col].summary);
    colOf[k] = col;
    targets.push({
      x: x1 - (col + 0.5) * colW, y: top + row * s * 1.22, s, a: 0.5, c: INK, g: G(text[row % text.length]),
    });
  }
  const readCount = (local: number) => Math.floor(clamp(local * 1.25) * cols);
  return {
    drift: 0.6,
    targets,
    tint: (k, local) => (colOf[k] >= 0 && colOf[k] < readCount(local) ? GOLD : undefined),
    overlay: (ctx, { alpha, local }) => {
      const done = readCount(local);
      ctx.globalAlpha = alpha;
      ctx.textAlign = "center";
      ctx.font = `${mobile ? 9 : 11}px ${SERIF}`;
      for (let c = 0; c < cols; c++) {
        const cx = x1 - (c + 0.5) * colW;
        ctx.fillStyle = c < done ? "#ecc98a" : "rgba(239, 233, 220, 0.38)";
        ctx.fillText(cnNum(c + 1), cx, y0 + 14);
      }
      if (done < cols) {
        const cx = x1 - (done + 0.5) * colW;
        const grad = ctx.createLinearGradient(0, top, 0, y1);
        grad.addColorStop(0, "rgba(236, 201, 138, 0)");
        grad.addColorStop(0.5, "rgba(236, 201, 138, 0.22)");
        grad.addColorStop(1, "rgba(236, 201, 138, 0)");
        ctx.fillStyle = grad;
        ctx.fillRect(cx - colW / 2, top - 10, colW, y1 - top + 10);
      }
      ctx.textAlign = mobile ? "left" : "right";
      ctx.font = `12px ${SANS}`;
      ctx.fillStyle = "rgba(236, 201, 138, 0.85)";
      const words = Math.round((demo.chapters.slice(0, done).reduce((s2, c) => s2 + c.words, 0)) / 100) / 100;
      ctx.fillText(`已读 ${done} / ${cols} 回 · ${words} 万字`, mobile ? x0 : x1, y1 + 26);
    },
  };
};

// ---------- 2 · 人物星图：每颗星由这个人物的名字和印象聚成 ----------
interface CastNode { id: string; x: number; y: number; r: number; color: number; index: number }
export const castScene = (w: number, h: number, n: number, G: GlyphOf): Scene => {
  const { x0, x1, y0, y1, mobile } = stage(w, h);
  const r = rng(23);
  const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
  const scale = Math.min((x1 - x0) / 620, (y1 - y0) / 560, 1.15);
  const nodes: CastNode[] = demo.characters.map((c, i) => ({
    id: c.id, index: i, x: cx + (r() - 0.5) * 200, y: cy + (r() - 0.5) * 200,
    r: (9 + (c.importance / 100) ** 1.4 * 30) * Math.max(scale, 0.55), color: castColor(i, c.role),
  }));
  const ids = new Set(nodes.map((nd) => nd.id));
  const links = demo.relationships.filter((l) => ids.has(l.source) && ids.has(l.target)).map((l) => ({ source: l.source, target: l.target, rel: l }));
  const sim = forceSimulation(nodes as never[])
    .force("link", forceLink(links.map((l) => ({ ...l })) as never[]).id((d: unknown) => (d as CastNode).id).distance(125 * Math.max(scale, 0.6)).strength(0.5))
    .force("charge", forceManyBody().strength(-420 * Math.max(scale, 0.5)))
    .force("collide", forceCollide().radius((d: unknown) => (d as CastNode).r + 22))
    .force("x", forceX(cx).strength(0.06 * ((y1 - y0) / (x1 - x0)) + 0.02))
    .force("y", forceY(cy).strength(0.09))
    .stop();
  for (let i = 0; i < 300; i++) sim.tick();
  for (const nd of nodes) {
    nd.x = clamp(nd.x, x0 + nd.r + 20, x1 - nd.r - 20);
    nd.y = clamp(nd.y, y0 + nd.r + 10, y1 - nd.r - 30);
  }
  const pos = new Map(nodes.map((nd) => [nd.id, nd]));

  // 粒子按星的面积分配，剩下的散作背景微尘。
  const budget = Math.floor(n * 0.86);
  const area = nodes.reduce((s, nd) => s + nd.r * nd.r, 0);
  const counts = nodes.map((nd) => Math.max(Math.round((nd.r * nd.r / area) * budget), 12));
  const targets: Target[] = [];
  nodes.forEach((nd, i) => {
    const c = demo.characters[i];
    const text = hanzi(c.name + c.name + c.identity + c.summary + c.personality.join(""));
    const m = counts[i];
    for (let j = 0; j < m && targets.length < n; j++) {
      const q = (j + 0.5) / m;
      const rad = nd.r * Math.sqrt(q);
      const ang = j * 2.399963 + i;
      targets.push({
        x: nd.x + Math.cos(ang) * rad, y: nd.y + Math.sin(ang) * rad,
        s: clamp((nd.r / Math.sqrt(m)) * 2.1, 5, 12), a: 0.9 - q * 0.5, c: nd.color, g: G(text[j % text.length]),
      });
    }
  });
  while (targets.length < n) targets.push({ x: x0 + r() * (x1 - x0), y: y0 + r() * (y1 - y0), s: 6 + r() * 4, a: 0.07 + r() * 0.08, c: INK });

  return {
    drift: 2.5,
    targets,
    overlay: (ctx, { alpha, local, pointer, time, w: W, h: H }: OverlayInfo) => {
      let hot: CastNode | null = null;
      if (pointer.active && alpha > 0.6) {
        for (const nd of nodes) if (Math.hypot(pointer.x - nd.x, pointer.y - nd.y) < nd.r + 10) hot = nd;
      }
      const grow = clamp(local * 1.6 + 0.15);
      ctx.lineCap = "round";
      for (const l of links) {
        const a = pos.get(l.source)!, b = pos.get(l.target)!;
        const on = !hot || l.source === hot.id || l.target === hot.id;
        ctx.globalAlpha = alpha * (on ? (hot ? 0.95 : 0.5) : 0.06);
        ctx.strokeStyle = RELATION_COLOR[l.rel.category];
        ctx.lineWidth = 0.6 + l.rel.strength * 0.35 + (hot && on ? 0.8 : 0);
        ctx.setLineDash(l.rel.category === "rival" || l.rel.category === "enemy" ? [5, 4] : []);
        ctx.beginPath();
        ctx.moveTo(a.x, a.y);
        ctx.lineTo(a.x + (b.x - a.x) * grow, a.y + (b.y - a.y) * grow);
        ctx.stroke();
        if (hot && on && l.rel.label) {
          const mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2;
          ctx.setLineDash([]);
          ctx.font = `12px ${SANS}`;
          const tw = ctx.measureText(l.rel.label).width + 14;
          ctx.globalAlpha = alpha;
          ctx.fillStyle = "rgba(239, 233, 220, 0.92)";
          ctx.beginPath(); ctx.roundRect(mx - tw / 2, my - 10, tw, 20, 10); ctx.fill();
          ctx.fillStyle = "#14161b";
          ctx.textAlign = "center";
          ctx.fillText(l.rel.label, mx, my + 4);
        }
      }
      ctx.setLineDash([]);
      ctx.textAlign = "center";
      for (const nd of nodes) {
        const c = demo.characters[nd.index];
        const on = !hot || hot === nd || links.some((l) => (l.source === hot!.id && l.target === nd.id) || (l.target === hot!.id && l.source === nd.id));
        ctx.globalAlpha = alpha * (on ? 1 : 0.25);
        // 星的呼吸光晕
        const pulse = 0.5 + 0.5 * Math.sin(time * 0.0016 + nd.index);
        const glow = ctx.createRadialGradient(nd.x, nd.y, 0, nd.x, nd.y, nd.r * 2.1);
        glow.addColorStop(0, CSS_COLOR[nd.color] + "44");
        glow.addColorStop(1, CSS_COLOR[nd.color] + "00");
        ctx.fillStyle = glow;
        ctx.globalAlpha = alpha * (on ? 0.55 + pulse * 0.3 : 0.1);
        ctx.beginPath(); ctx.arc(nd.x, nd.y, nd.r * 2.1, 0, Math.PI * 2); ctx.fill();
        ctx.globalAlpha = alpha * (on ? 1 : 0.25);
        ctx.font = `${hot === nd ? 700 : 500} ${mobile ? 11 : 13}px ${SERIF}`;
        ctx.fillStyle = hot === nd ? "#fff6e3" : "rgba(239, 233, 220, 0.86)";
        ctx.fillText(c.name, nd.x, nd.y + nd.r + 16);
      }
      if (hot) {
        const c = demo.characters[hot.index];
        ctx.globalAlpha = alpha;
        const rel = links.filter((l) => l.source === hot!.id || l.target === hot!.id).length;
        tooltip(ctx, hot.x, hot.y - hot.r, W, H, c.name, `${c.identity.slice(0, 14)} · ${rel} 段关系`, c.summary, CSS_COLOR[hot.color]);
      }
    },
  };
};

// ---------- 3 · 张力成山：山脊就是逐回张力，月悬最高潮 ----------
function ridge(w: number, h: number) {
  const { x0, x1, y0, y1 } = stage(w, h);
  const T = demo.chapters.map((c) => c.tension);
  const n = T.length;
  const base = y1 - 40;
  const amp = (base - y0) * 0.8;
  const xs = (i: number) => x0 + ((i + 0.5) / n) * (x1 - x0);
  const pts = T.map((t, i) => [xs(i), base - (t / 100) * amp] as const);
  // Catmull-Rom 采样，得到可按参数取点的平滑山脊。
  const samples: [number, number][] = [];
  const steps = 14;
  for (let i = 0; i < n - 1; i++) {
    const p0 = pts[Math.max(i - 1, 0)], p1 = pts[i], p2 = pts[i + 1], p3 = pts[Math.min(i + 2, n - 1)];
    for (let s = 0; s < steps; s++) {
      const t = s / steps, t2 = t * t, t3 = t2 * t;
      const f = (a: number, b: number, c: number, d: number) => 0.5 * (2 * b + (-a + c) * t + (2 * a - 5 * b + 4 * c - d) * t2 + (-a + 3 * b - 3 * c + d) * t3);
      samples.push([f(p0[0], p1[0], p2[0], p3[0]), f(p0[1], p1[1], p2[1], p3[1])]);
    }
  }
  samples.push([pts[n - 1][0], pts[n - 1][1]]);
  const yAt = (x: number) => {
    if (x <= samples[0][0]) return samples[0][1];
    for (let i = 1; i < samples.length; i++) if (samples[i][0] >= x) {
      const [ax, ay] = samples[i - 1], [bx, by] = samples[i];
      return ay + ((x - ax) / (bx - ax || 1)) * (by - ay);
    }
    return samples[samples.length - 1][1];
  };
  return { x0, x1, y0, y1, base, xs, pts, samples, yAt };
}

export const mountainScene = (w: number, h: number, n: number): Scene => {
  const R = ridge(w, h);
  const { mobile } = stage(w, h);
  const r = rng(31);
  const onRidge = Math.floor(n * 0.3);
  const targets: Target[] = [];
  for (let k = 0; k < n; k++) {
    if (k < onRidge) {
      const s = R.samples[Math.floor((k / onRidge) * (R.samples.length - 1))];
      targets.push({ x: s[0] + (r() - 0.5) * 3, y: s[1] + (r() - 0.5) * 3, s: 7 + r() * 3, a: 0.85, c: GOLD });
    } else {
      const x = R.pts[0][0] - 30 + r() * (R.pts[R.pts.length - 1][0] - R.pts[0][0] + 60);
      const top = R.yAt(x);
      const depth = r() ** 0.8;
      targets.push({ x, y: top + 8 + depth * (R.base + 34 - top), s: 6 + r() * 5, a: 0.06 + (1 - depth) ** 1.6 * 0.5, c: depth < 0.35 ? BLUE : INK });
    }
  }
  const peak = demoStats.peak - 1;
  const ev = (ch: number) => demo.events.find((e) => e.chapter === ch && (e.beat === "climax" || e.beat === "turn"));
  return {
    drift: 0.8,
    targets,
    overlay: (ctx, { alpha, local, pointer, time, w: W, h: H }) => {
      ctx.globalAlpha = alpha;
      // 月亮
      const [px, py] = R.pts[peak];
      const my = py - (mobile ? 54 : 86) - (1 - clamp(local * 2 + 0.3)) * 30;
      const glow = ctx.createRadialGradient(px, my, 0, px, my, mobile ? 90 : 150);
      glow.addColorStop(0, "rgba(248, 231, 187, 0.42)");
      glow.addColorStop(0.4, "rgba(229, 85, 59, 0.1)");
      glow.addColorStop(1, "rgba(229, 85, 59, 0)");
      ctx.fillStyle = glow;
      ctx.beginPath(); ctx.arc(px, my, mobile ? 90 : 150, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = "#f8e7bb";
      ctx.shadowColor = "rgba(248, 231, 187, 0.9)";
      ctx.shadowBlur = 24;
      ctx.beginPath(); ctx.arc(px, my, mobile ? 13 : 19, 0, Math.PI * 2); ctx.fill();
      ctx.shadowBlur = 0;
      // 山脊描金
      ctx.strokeStyle = "rgba(236, 201, 138, 0.7)";
      ctx.lineWidth = 1.4;
      ctx.beginPath();
      const upto = Math.floor(clamp(local * 1.6 + 0.3) * (R.samples.length - 1));
      R.samples.slice(0, upto + 1).forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
      ctx.stroke();
      // 转折与高潮
      ctx.textAlign = "center";
      R.pts.forEach(([x, y], i) => {
        const e = ev(i + 1);
        if (!e) return;
        ctx.fillStyle = e.beat === "climax" ? "#ee6247" : "#ecc98a";
        ctx.beginPath(); ctx.arc(x, y, e.beat === "climax" ? 4.5 : 3, 0, Math.PI * 2); ctx.fill();
      });
      // 分幕
      ctx.font = `${mobile ? 11 : 13}px ${SERIF}`;
      demo.acts.forEach((act, i) => {
        const a = R.xs(act.start - 1) - (R.xs(1) - R.xs(0)) / 2, b = R.xs(act.end - 1) + (R.xs(1) - R.xs(0)) / 2;
        ctx.fillStyle = "rgba(239, 233, 220, 0.12)";
        ctx.fillRect(a + 1, R.base + 44, b - a - 2, 2);
        ctx.fillStyle = i === demo.acts.length - 1 ? "#ecc98a" : "rgba(239, 233, 220, 0.6)";
        if (!mobile || b - a > 40) ctx.fillText(act.title, (a + b) / 2, R.base + 64);
      });
      ctx.font = `600 ${mobile ? 12 : 13}px ${SERIF}`;
      ctx.fillStyle = "#f8e7bb";
      const label = `第${cnNum(peak + 1)}回 · ${ev(peak + 1)?.title ?? ""}`;
      const lw = ctx.measureText(label).width;
      ctx.fillText(label, clamp(px, lw / 2 + 10, W - lw / 2 - 10), my - (mobile ? 22 : 32));
      // 指针所在的那一回
      if (pointer.active && alpha > 0.6 && pointer.x > R.x0 && pointer.x < R.x1 && pointer.y > R.y0 - 40 && pointer.y < R.base + 70) {
        const col = (R.x1 - R.x0) / R.pts.length;
        const i = clamp(Math.floor((pointer.x - R.x0) / col), 0, R.pts.length - 1);
        const [x, y] = R.pts[i];
        const ch = demo.chapters[i];
        ctx.strokeStyle = "rgba(236, 201, 138, 0.35)";
        ctx.setLineDash([3, 4]);
        ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x, R.base + 40); ctx.stroke();
        ctx.setLineDash([]);
        ctx.fillStyle = "#14161b";
        ctx.strokeStyle = "#ecc98a";
        ctx.lineWidth = 2;
        ctx.beginPath(); ctx.arc(x, y, 5 + Math.sin(time * 0.006), 0, Math.PI * 2); ctx.fill(); ctx.stroke();
        tooltip(ctx, x, y, W, H, `第${cnNum(i + 1)}回`, `张力 ${ch.tension}`, ch.summary, "#ecc98a");
      }
    },
  };
};

// ---------- 4 · 伏笔千里：埋下与回收之间拉起一道弧 ----------
export const foreshadowScene = (w: number, h: number, n: number): Scene => {
  const { x0, x1, y0, y1, mobile } = stage(w, h);
  const r = rng(41);
  const cols = demo.chapters.length;
  const xs = (ch: number) => x0 + ((ch - 0.5) / cols) * (x1 - x0);
  const axis = y1 - 30;
  const open = x1 + 10;
  type Arc = { a: number; b: number; hgt: number; f: (typeof demo.foreshadowings)[number]; done: boolean };
  const arcs: Arc[] = [];
  demo.foreshadowings.forEach((f, j) => {
    const a = xs(f.plant.chapter);
    const ends = f.payoffs.length ? f.payoffs.map((p) => xs(p.chapter) + (p.chapter === f.plant.chapter ? 18 : 0)) : [open + 30];
    for (const b of ends) {
      const span = Math.abs(b - a);
      arcs.push({ a, b, f, done: f.payoffs.length > 0, hgt: Math.min(span * 0.55 + 26 + (j % 3) * 10, (axis - y0) * 0.92) });
    }
  });
  const point = (arc: Arc, t: number) => {
    const x = arc.a + (arc.b - arc.a) * t;
    return [x, axis - Math.sin(t * Math.PI) * arc.hgt] as const;
  };
  const lens = arcs.map((a) => Math.abs(a.b - a.a) * 1.3 + a.hgt);
  const total = lens.reduce((s, l) => s + l, 0);
  const use = Math.floor(n * 0.72);
  const targets: Target[] = [];
  arcs.forEach((arc, i) => {
    const m = Math.round((lens[i] / total) * use);
    const color = arc.f.status === "resolved" ? GREEN : arc.f.status === "partial" ? GOLD : CINNABAR;
    for (let j = 0; j < m && targets.length < n; j++) {
      const t = (j + r() * 0.6) / m;
      const [x, y] = point(arc, t);
      const fadeOut = arc.done ? 1 : 1 - clamp((x - x1 + 60) / 80);
      targets.push({ x: x + (r() - 0.5) * 3, y: y + (r() - 0.5) * 3, s: 6 + r() * 3, a: (0.75 + r() * 0.2) * fadeOut, c: color });
    }
  });
  // 剩下的粒子铺成章节轴
  const rest = n - targets.length;
  for (let k = 0; k < rest; k++) {
    targets.push({ x: x0 + (k / rest) * (x1 - x0), y: axis + 14 + (r() - 0.5) * 8, s: 5 + r() * 3, a: 0.16, c: INK });
  }
  return {
    drift: 0.8,
    targets,
    overlay: (ctx, { alpha, pointer, time, w: W, h: H }) => {
      ctx.globalAlpha = alpha;
      let hot: Arc | null = null;
      if (pointer.active && alpha > 0.6) {
        let best = 26;
        for (const arc of arcs) {
          for (let t = 0; t <= 1; t += 0.05) {
            const [x, y] = point(arc, t);
            const d = Math.hypot(pointer.x - x, pointer.y - y);
            if (d < best) { best = d; hot = arc; }
          }
        }
      }
      // 沿弧流动的光点：从埋下流向回收
      for (const arc of arcs) {
        const on = !hot || hot.f.id === arc.f.id;
        const t = ((time * 0.00022 + arc.a * 0.003) % 1);
        const [x, y] = point(arc, t);
        ctx.globalAlpha = alpha * (on ? 1 : 0.15) * (arc.done ? 1 : 1 - clamp((x - x1 + 40) / 60));
        ctx.fillStyle = "#fff3d6";
        ctx.shadowColor = "#ecc98a";
        ctx.shadowBlur = 12;
        ctx.beginPath(); ctx.arc(x, y, 2.4, 0, Math.PI * 2); ctx.fill();
        ctx.shadowBlur = 0;
      }
      ctx.globalAlpha = alpha;
      ctx.strokeStyle = "rgba(239, 233, 220, 0.25)";
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(x0, axis); ctx.lineTo(x1, axis); ctx.stroke();
      ctx.textAlign = "center";
      ctx.font = `${mobile ? 9 : 11}px ${SERIF}`;
      for (let c = 1; c <= cols; c++) {
        if (mobile && c % 3 !== 1) continue;
        ctx.fillStyle = "rgba(239, 233, 220, 0.4)";
        ctx.fillText(cnNum(c), xs(c), axis + 34);
      }
      for (const f of demo.foreshadowings) {
        const x = xs(f.plant.chapter);
        ctx.globalAlpha = alpha * (!hot || hot.f.id === f.id ? 1 : 0.2);
        ctx.save();
        ctx.translate(x, axis);
        ctx.rotate(Math.PI / 4);
        ctx.fillStyle = "#14161b";
        ctx.strokeStyle = "#efe9dc";
        ctx.lineWidth = 1.4;
        ctx.fillRect(-4, -4, 8, 8);
        ctx.strokeRect(-4, -4, 8, 8);
        ctx.restore();
      }
      ctx.globalAlpha = alpha;
      if (hot) {
        const [x, y] = point(hot, 0.5);
        const pay = hot.f.payoffs.map((p) => `第${cnNum(p.chapter)}回`).join("、");
        const sub = `第${cnNum(hot.f.plant.chapter)}回埋下 → ${pay ? pay + "回收" : "尚未回收"}`;
        tooltip(ctx, x, y, W, H, hot.f.title, sub, hot.f.description, hot.f.status === "resolved" ? "#72c9a9" : hot.f.status === "partial" ? "#ecc98a" : "#ee6247");
      }
    },
  };
};

export const SCENES = [heroScene, readScene, castScene, mountainScene, foreshadowScene];
